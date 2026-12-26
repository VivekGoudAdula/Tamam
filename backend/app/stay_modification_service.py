"""V0 Stay Extension & Early Departure engine (reusing availability, approvals,
payments, and checkout).
"""

import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from pymongo.errors import OperationFailure

from app.booking_service import (
    _compute_price_snapshot,
    _date_to_utc_dt,
    _find_free_rooms_by_type,
    _parse_iso_date,
    get_booking_settings,
)
from app.email_service import queue_simple_stay_email
from app.policy import create_approval_record
from app.task_service import parse_object_id, record_audit_event
from app.tenant import TenantDatabase


def _to_date(val: Any) -> date:
    """Convert a datetime or ISO string into a UTC date."""
    if isinstance(val, datetime):
        return val.date()
    return _parse_iso_date(str(val)[:10], "date")


def _fmt_date_with_weekday(d: date) -> str:
    """Format date as 'Mon 21 Dec 2026'."""
    return d.strftime("%a %d %b %Y")


async def _resolve_reservation_room_context(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    reservation: dict[str, Any],
) -> tuple[str, float, str, dict[str, Any] | None]:
    """Return (room_type_name, nightly_rate, currency, booking_doc) for a reservation."""
    currency = str(hotel_doc.get("currency") or "AED")
    booking_doc = None
    if reservation.get("booking_code"):
        booking_doc = await db["bookings"].find_one({"code": reservation["booking_code"]})

    room_number = str(reservation.get("room_number") or "")
    room_doc = await db["rooms"].find_one({"number": room_number}) if room_number else None
    room_type_name = str(
        (booking_doc or {}).get("room_type")
        or (room_doc or {}).get("type")
        or reservation.get("room_type")
        or "Standard"
    )

    nightly_rate = 0.0
    if booking_doc and isinstance(booking_doc.get("price_snapshot"), dict):
        nightly_rate = float(booking_doc["price_snapshot"].get("nightly_rate") or 0.0)
        currency = str(booking_doc["price_snapshot"].get("currency") or currency)
    if nightly_rate <= 0:
        rt_doc = await db["room_types"].find_one({"name": room_type_name})
        if rt_doc:
            nightly_rate = float(rt_doc.get("base_rate") or rt_doc.get("rate") or 0.0)

    return room_type_name, nightly_rate, currency, booking_doc


async def propose_extension(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    reservation: dict[str, Any],
    *,
    new_check_out_str: str,
) -> dict[str, Any]:
    """Read-only check & pricing for extending an in-house stay to new_check_out."""
    stay_status = str(reservation.get("status") or "")
    if stay_status not in {"in_house", "arriving", "departing"}:
        return {
            "ok": False,
            "error": (
                "Stay extensions can only be requested once you have checked in (in-house). "
                "Before arrival, please manage or rebook from your confirmation link."
            ),
        }

    try:
        new_co = _parse_iso_date(new_check_out_str, "new_check_out")
    except HTTPException as exc:
        return {"ok": False, "error": str(exc.detail)}

    old_ci = _to_date(reservation["check_in"])
    old_co = _to_date(reservation["check_out"])
    if new_co <= old_co:
        return {
            "ok": False,
            ("error"): (
                "New check-out ("
                f"{_fmt_date_with_weekday(new_co)}"
                ") must be after your current check-out ("
                f"{_fmt_date_with_weekday(old_co)}"
                ")."
            ),
        }

    settings = await get_booking_settings(db)
    total_nights = (new_co - old_ci).days
    if total_nights > settings["max_nights"]:
        return {
            "ok": False,
            "error": f"Total stay cannot exceed {settings['max_nights']} nights.",
        }

    extra_nights = (new_co - old_co).days
    room_number = str(reservation.get("room_number") or "")
    room_type_name, nightly_rate, currency, _booking = await _resolve_reservation_room_context(
        db, hotel_doc, reservation
    )

    free_by_type = await _find_free_rooms_by_type(
        db, _date_to_utc_dt(old_co), _date_to_utc_dt(new_co)
    )
    free_same_type = free_by_type.get(room_type_name, [])
    current_room_free = room_number in free_same_type
    alternatives = [r for r in free_same_type if r != room_number]

    if not current_room_free and not alternatives:
        return {
            "ok": False,
            "room_available": False,
            "alternatives": [],
            "error": (
                f"Room {room_number} and all other {room_type_name} rooms are booked for "
                f"{_fmt_date_with_weekday(old_co)} to {_fmt_date_with_weekday(new_co)}."
            ),
        }

    price_snapshot = _compute_price_snapshot(nightly_rate, extra_nights, currency, settings)
    policy_text = (
        "Automatic approval is enabled for same-room extensions; payment is required within "
        f"{settings['extension_payment_expiry_minutes']} minutes."
        if settings["auto_approve_extensions"] and current_room_free
        else (
            "Requires manager approval. Once approved, payment link stays valid for "
            f"{settings['extension_payment_expiry_minutes']}"
            " minutes."
        )
    )
    if not current_room_free and alternatives:
        policy_text = (
            f"Room {room_number} is booked for those nights, so a move to {room_type_name} "
            f"(available rooms: {', '.join(alternatives[:5])}) requires manager approval."
        )

    card = {
        "type": "extension_proposal",
        "card_id": f"ext_{secrets.token_hex(6)}",
        "booking_code": reservation.get("booking_code") or "",
        "room_number": room_number,
        "room_type": room_type_name,
        "old_check_out": old_co.isoformat(),
        "old_check_out_label": _fmt_date_with_weekday(old_co),
        "new_check_out": new_co.isoformat(),
        "new_check_out_label": _fmt_date_with_weekday(new_co),
        "extra_nights": extra_nights,
        "room_available": current_room_free,
        "alternative_rooms": alternatives[:5],
        "price_snapshot": price_snapshot,
        "policy_text": policy_text,
        "auto_approve": bool(settings["auto_approve_extensions"] and current_room_free),
    }
    return {"ok": True, "card": card}


async def _run_in_tx(db: TenantDatabase, fn: Any) -> Any:
    """Run fn(session) inside a MongoDB transaction, falling back on standalone."""
    client = (
        db._col.database.client if hasattr(db, "_col") else db["reservations"]._col.database.client
    )
    try:
        async with client.start_session() as session:
            async with await session.start_transaction():
                return await fn(session=session)
    except OperationFailure as exc:
        if "Transaction numbers" in str(exc) or exc.code in (20, 263):
            return await fn(session=None)
        raise


async def _post_guest_chat_note(db: TenantDatabase, guest_id: str, text: str) -> None:
    """Append an assistant status message in the guest's stay chat."""
    await db["chat_messages"].insert_one(
        {
            "guest_id": guest_id,
            "role": "assistant",
            "content": text,
            "tasks_created": [],
            "channel": "web",
            "created_at": datetime.now(UTC),
        }
    )


async def _get_guest_lang(db: TenantDatabase, guest_id: str, reservation: dict[str, Any]) -> str:
    """Resolve guest reply language."""
    lang = reservation.get("reply_language")
    if lang in {"en", "ar", "hi", "ru"}:
        return str(lang)
    try:
        u = await db["users"].find_one({"_id": parse_object_id(guest_id, "User")})
        if u and u.get("reply_language") in {"en", "ar", "hi", "ru"}:
            return str(u["reply_language"])
    except Exception:
        pass
    return "en"


async def request_extension(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    reservation: dict[str, Any],
    *,
    guest_id: str,
    new_check_out_str: str,
    target_room_number: str | None = None,
) -> dict[str, Any]:
    """Create a stay_extensions request + manager approval (or auto-approve if enabled)."""
    prop = await propose_extension(db, hotel_doc, reservation, new_check_out_str=new_check_out_str)
    if not prop.get("ok"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=prop.get("error") or "Extension unavailable.",
        )
    card = prop["card"]
    now = datetime.now(UTC)
    _, _, _, booking_doc = await _resolve_reservation_room_context(db, hotel_doc, reservation)
    assigned_room = target_room_number or card["room_number"]

    ext_doc = {
        "type": "extension",
        "reservation_id": str(reservation["_id"]),
        "booking_id": str(booking_doc["_id"]) if booking_doc else None,
        "booking_code": reservation.get("booking_code") or "",
        "guest_id": guest_id,
        "guest_name": reservation.get("guest_name") or "Guest",
        "guest_email": reservation.get("guest_email") or "",
        "guest_phone": (booking_doc or {}).get("guest_phone") or "",
        "room_number": card["room_number"],
        "assigned_room_number": assigned_room,
        "room_type": card["room_type"],
        "old_check_out": _date_to_utc_dt(_parse_iso_date(card["old_check_out"], "old_check_out")),
        "new_check_out": _date_to_utc_dt(_parse_iso_date(card["new_check_out"], "new_check_out")),
        "extra_nights": card["extra_nights"],
        "room_available": card["room_available"],
        "alternative_rooms": card["alternative_rooms"],
        "price_snapshot": card["price_snapshot"],
        "policy_text": card["policy_text"],
        "status": "pending_approval",
        "created_at": now,
        "updated_at": now,
    }
    res = await db["stay_extensions"].insert_one(ext_doc)
    ext_id = str(res.inserted_id)

    summary = (
        f"Extend stay {card['extra_nights']} night(s) to {card['new_check_out_label']} "
        f"({card['price_snapshot']['currency']} {card['price_snapshot']['total']:.2f})"
    )
    availability = (
        "Yes" if card["room_available"]
        else "No (alternatives: " + ", ".join(card["alternative_rooms"]) + ")"
    )
    stay_summary = (
        "Room "
        f"{card['room_number']}"
        " ("
        f"{card['room_type']}"
        ") · Current check-out: "
        f"{card['old_check_out_label']}"
        " · Room free: "
        f"{availability}"
    )
    approval = await create_approval_record(
        db,
        guest_id=guest_id,
        guest_name=str(reservation.get("guest_name") or "Guest"),
        room=str(reservation.get("room_number") or ""),
        tier="normal",
        action_type="stay_modification",
        summary=summary,
        triggering_rule="stay_modification",
        proposed_by="guest",
        details={
            "kind": "extension",
            "extension_id": ext_id,
            "room_available": card["room_available"],
            "alternative_rooms": card["alternative_rooms"],
            "price_snapshot": card["price_snapshot"],
            "stay_summary": stay_summary,
            "new_check_out": card["new_check_out"],
        },
    )
    await db["stay_extensions"].update_one(
        {"_id": res.inserted_id},
        {"$set": {"approval_id": approval["id"]}},
    )
    await record_audit_event(
        db,
        actor_id=guest_id,
        actor_role="guest",
        actor_type="user",
        action="extension.requested",
        task_id=ext_id,
        status_before=None,
        status_after="pending_approval",
        note=summary,
    )

    settings = await get_booking_settings(db)
    if settings["auto_approve_extensions"] and card["room_available"]:
        await db["approvals"].update_one(
            {"_id": parse_object_id(approval["id"], "Approval")},
            {
                "$set": {
                    "status": "approved",
                    "decision_note": "Auto-approved by hotel policy",
                    "decided_by": "system",
                    "decided_at": now,
                }
            },
        )
        return await approve_extension_request(
            db,
            hotel_doc,
            ext_id,
            actor_id="system",
            actor_role="system",
            note="Auto-approved",
            auto=True,
        )

    await _post_guest_chat_note(
        db,
        guest_id,
        (
            "Your stay extension request to "
            f"{card['new_check_out_label']}"
            " has been sent to the manager for approval."
        ),
    )
    fresh = await db["stay_extensions"].find_one({"_id": res.inserted_id}) or ext_doc
    return _serialize_extension(fresh)


async def approve_extension_request(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    extension_id: str,
    *,
    actor_id: str,
    actor_role: str,
    note: str | None = None,
    target_room_number: str | None = None,
    auto: bool = False,
) -> dict[str, Any]:
    """Re-check room in a transaction and issue a payment link for the extra nights."""
    oid = parse_object_id(extension_id, "Extension")
    ext_doc = await db["stay_extensions"].find_one({"_id": oid})
    if ext_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Extension request not found"
        )

    if ext_doc["status"] in {"approved_awaiting_payment", "confirmed"}:
        return _serialize_extension(ext_doc)

    chosen_room = (
        target_room_number or ext_doc.get("assigned_room_number") or ext_doc["room_number"]
    )
    old_co = ext_doc["old_check_out"]
    new_co = ext_doc["new_check_out"]

    async def _recheck_tx(session: Any = None) -> tuple[bool, list[str]]:
        free_by_type = await _find_free_rooms_by_type(db, old_co, new_co, session=session)
        free_list = free_by_type.get(ext_doc["room_type"], [])
        if chosen_room in free_list:
            return True, free_list
        return False, free_list

    room_ok, free_list = await _run_in_tx(db, _recheck_tx)
    now = datetime.now(UTC)

    if not room_ok:
        alternatives = [r for r in free_list if r != ext_doc["room_number"]]
        await db["stay_extensions"].update_one(
            {"_id": oid},
            {
                "$set": {
                    "status": "room_taken_needs_move",
                    "room_available": False,
                    "alternative_rooms": alternatives,
                    "updated_at": now,
                }
            },
        )
        msg = f"Room {chosen_room} was booked while processing your extension. " + (
            (
                "Same-type rooms available for a room move (with manager approval): "
                f"{', '.join(alternatives[:5])}"
                "."
            )
            if alternatives
            else "No same-type rooms remain available for those dates."
        )
        await _post_guest_chat_note(db, ext_doc["guest_id"], msg)
        fresh = await db["stay_extensions"].find_one({"_id": oid}) or ext_doc
        return _serialize_extension(fresh)

    settings = await get_booking_settings(db)
    expiry_mins = int(settings.get("extension_payment_expiry_minutes") or 120)
    expires_at = now + timedelta(minutes=expiry_mins)

    from app.payment_service import create_extension_payment_link

    pay_res = await create_extension_payment_link(
        db, hotel_doc, ext_doc, assigned_room=chosen_room, expires_at=expires_at
    )

    await db["stay_extensions"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": "approved_awaiting_payment",
                "assigned_room_number": chosen_room,
                "payment_id": pay_res["id"],
                "payment_url": pay_res["link_url"],
                "payment_expires_at": expires_at,
                "approved_at": now,
                "updated_at": now,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role=actor_role,
        actor_type="system" if auto else "user",
        action="extension.auto_approved" if auto else "extension.approved",
        task_id=extension_id,
        status_before=ext_doc["status"],
        status_after="approved_awaiting_payment",
        note=note or f"Payment link created ({pay_res['currency']} {pay_res['amount']})",
    )

    new_co_label = _fmt_date_with_weekday(_to_date(new_co))
    chat_msg = (
        "Your stay extension to "
        f"{new_co_label}"
        " is approved! Please complete payment of "
        f"{pay_res['currency']}"
        " "
        f"{pay_res['amount']}"
        " within "
        f"{expiry_mins}"
        " minutes using this link: "
        f"{pay_res['link_url']}"
    )
    await _post_guest_chat_note(db, ext_doc["guest_id"], chat_msg)

    if ext_doc.get("guest_email"):
        res_doc = (
            await db["reservations"].find_one(
                {"_id": parse_object_id(ext_doc["reservation_id"], "Res")}
            )
            or {}
        )
        lang = await _get_guest_lang(db, ext_doc["guest_id"], res_doc)
        await queue_simple_stay_email(
            db,
            hotel_doc=hotel_doc,
            to_email=ext_doc["guest_email"],
            guest_name=ext_doc.get("guest_name") or "Guest",
            language=lang,
            email_type="extension_payment_link",
            subject=f"Complete payment to extend your stay — {hotel_doc.get('name', 'Hotel')}",
            heading="Your stay extension is approved",
            body_lines=[
                f"New check-out date: {new_co_label}",
                f"Room: {chosen_room} ({ext_doc['room_type']})",
                f"Amount due: {pay_res['currency']} {pay_res['amount']}",
                f"Please pay within {expiry_mins} minutes to confirm your extension.",
            ],
            cta_label="Pay now",
            cta_url=pay_res["link_url"],
            booking_code=ext_doc.get("booking_code") or "",
        )

    fresh = await db["stay_extensions"].find_one({"_id": oid}) or ext_doc
    return _serialize_extension(fresh)


async def decline_extension_request(
    db: TenantDatabase,
    extension_id: str,
    *,
    actor_id: str,
    reason: str,
) -> dict[str, Any]:
    """Decline a pending extension request and notify the guest."""
    oid = parse_object_id(extension_id, "Extension")
    ext_doc = await db["stay_extensions"].find_one({"_id": oid})
    if ext_doc is None:
        return {}
    now = datetime.now(UTC)
    await db["stay_extensions"].update_one(
        {"_id": oid},
        {"$set": {"status": "declined", "decline_reason": reason, "updated_at": now}},
    )
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="extension.declined",
        task_id=extension_id,
        status_before=ext_doc["status"],
        status_after="declined",
        note=reason,
    )
    await _post_guest_chat_note(
        db,
        ext_doc["guest_id"],
        f"Your stay extension request was declined: {reason}",
    )
    fresh = await db["stay_extensions"].find_one({"_id": oid}) or ext_doc
    return _serialize_extension(fresh)


async def confirm_extension_from_payment(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    payment_doc: dict[str, Any],
) -> None:
    """Atomically move check_out on reservation and booking when extension payment is verified."""
    ext_id = payment_doc.get("extension_id")
    if not ext_id:
        return
    oid = parse_object_id(str(ext_id), "Extension")
    ext_doc = await db["stay_extensions"].find_one({"_id": oid})
    if ext_doc is None or ext_doc.get("status") == "confirmed":
        return

    now = datetime.now(UTC)
    new_co = ext_doc["new_check_out"]
    assigned_room = ext_doc.get("assigned_room_number") or ext_doc["room_number"]
    res_oid = parse_object_id(ext_doc["reservation_id"], "Reservation")

    async def _apply_tx(session: Any = None) -> None:
        res_doc = await db["reservations"].find_one({"_id": res_oid}, session=session)
        res_updates: dict[str, Any] = {
            "check_out": new_co,
            "room_number": assigned_room,
            "updated_at": now,
        }
        if res_doc and res_doc.get("status") == "departing":
            res_updates["status"] = "in_house"
        await db["reservations"].update_one(
            {"_id": res_oid}, {"$set": res_updates}, session=session
        )

        if ext_doc.get("booking_id"):
            b_oid = parse_object_id(ext_doc["booking_id"], "Booking")
            b_doc = await db["bookings"].find_one({"_id": b_oid}, session=session)
            if b_doc:
                ci_date = _to_date(b_doc["check_in"])
                new_nights = max(1, (_to_date(new_co) - ci_date).days)
                mod_entry = {
                    "type": "extension",
                    "old_check_out": _to_date(ext_doc["old_check_out"]).isoformat(),
                    "new_check_out": _to_date(new_co).isoformat(),
                    "extra_nights": ext_doc["extra_nights"],
                    "amount": payment_doc["amount"],
                    "currency": payment_doc["currency"],
                    "at": now.isoformat(),
                }
                await db["bookings"].update_one(
                    {"_id": b_oid},
                    {
                        "$set": {
                            "check_out": new_co,
                            "nights": new_nights,
                            "room_number": assigned_room,
                            "updated_at": now,
                        },
                        "$push": {"modifications": mod_entry},
                    },
                    session=session,
                )

        await db["stay_extensions"].update_one(
            {"_id": oid},
            {"$set": {"status": "confirmed", "confirmed_at": now, "updated_at": now}},
            session=session,
        )

    await _run_in_tx(db, _apply_tx)
    await record_audit_event(
        db,
        actor_id="cashfree",
        actor_role="system",
        actor_type="system",
        action="extension.confirmed",
        task_id=str(oid),
        status_before=ext_doc.get("status"),
        status_after="confirmed",
        note=(
            f"Check-out moved to {_fmt_date_with_weekday(_to_date(new_co))} (room {assigned_room})"
        ),
    )
    await _post_guest_chat_note(
        db,
        ext_doc["guest_id"],
        (
            "Payment received! Your stay is now extended to "
            f"{_fmt_date_with_weekday(_to_date(new_co))}"
            " in room "
            f"{assigned_room}"
            "."
        ),
    )


async def expire_stale_extensions(db: TenantDatabase) -> int:
    """Expire approved stay extensions whose payment window elapsed without payment."""
    now = datetime.now(UTC)
    cursor = db["stay_extensions"].find(
        {"status": "approved_awaiting_payment", "payment_expires_at": {"$lte": now}}
    )
    count = 0
    async for ext_doc in cursor:
        res = await db["stay_extensions"].update_one(
            {"_id": ext_doc["_id"], "status": "approved_awaiting_payment"},
            {"$set": {"status": "expired", "updated_at": now}},
        )
        if res.modified_count:
            count += 1
            if ext_doc.get("payment_id"):
                await db["payments"].update_one(
                    {
                        "_id": parse_object_id(ext_doc["payment_id"], "Payment"),
                        "status": {"$in": ["created", "pending"]},
                    },
                    {"$set": {"status": "expired", "updated_at": now}},
                )
            await record_audit_event(
                db,
                actor_id="system",
                actor_role="system",
                actor_type="system",
                action="extension.expired",
                task_id=str(ext_doc["_id"]),
                status_before="approved_awaiting_payment",
                status_after="expired",
                note="Extension payment window expired; room released",
            )
            await _post_guest_chat_note(
                db,
                ext_doc["guest_id"],
                (
                    "Your stay extension payment link has expired and the extra nights "
                    "were released. You can submit a new request anytime."
                ),
            )
    return count


async def propose_early_departure(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    reservation: dict[str, Any],
    *,
    date_str: str,
    time_str: str | None = None,
) -> dict[str, Any]:
    """Read-only proposal card for checking out earlier."""
    stay_status = str(reservation.get("status") or "")
    if stay_status not in {"in_house", "arriving", "departing"}:
        return {
            "ok": False,
            "error": "Early departure is only available for checked-in stays.",
        }

    try:
        new_co = _parse_iso_date(date_str, "date")
    except HTTPException as exc:
        return {"ok": False, "error": str(exc.detail)}

    from app.table_booking_service import _hotel_now

    hotel_today = _hotel_now(hotel_doc.get("timezone")).date()
    old_co = _to_date(reservation["check_out"])
    if new_co < hotel_today:
        return {"ok": False, "error": "Departure date cannot be in the past."}
    if new_co >= old_co:
        return {
            "ok": False,
            ("error"): (
                "Early departure date must be before your scheduled check-out ("
                f"{_fmt_date_with_weekday(old_co)}"
                ")."
            ),
        }

    unused_nights = (old_co - new_co).days
    settings = await get_booking_settings(db)
    refund_policy = settings["early_departure_refund_policy"]
    room_type_name, nightly_rate, currency, _ = await _resolve_reservation_room_context(
        db, hotel_doc, reservation
    )
    unused_estimate = round(nightly_rate * unused_nights, 2)
    policy_text = (
        (
            "Unused nights ("
            f"{unused_nights}"
            ") are eligible for a refund request (subject to manager approval)."
        )
        if refund_policy == "refund_on_request"
        else f"Per hotel policy, unused nights ({unused_nights}) are non-refundable."
    )
    if settings["early_departure_auto_refund"] and refund_policy == "refund_on_request":
        policy_text = (
            f"Unused nights ({unused_nights}) will be refunded automatically upon early departure."
        )

    card = {
        "type": "early_departure_proposal",
        "card_id": f"edp_{secrets.token_hex(6)}",
        "booking_code": reservation.get("booking_code") or "",
        "room_number": reservation.get("room_number") or "",
        "room_type": room_type_name,
        "old_check_out": old_co.isoformat(),
        "old_check_out_label": _fmt_date_with_weekday(old_co),
        "new_check_out": new_co.isoformat(),
        "new_check_out_label": _fmt_date_with_weekday(new_co),
        "departure_time": time_str or hotel_doc.get("check_out_time") or "12:00",
        "unused_nights": unused_nights,
        "unused_estimate": unused_estimate,
        "currency": currency,
        "refund_policy": refund_policy,
        "policy_text": policy_text,
    }
    return {"ok": True, "card": card}


async def confirm_early_departure(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    reservation: dict[str, Any],
    *,
    guest_id: str,
    date_str: str,
    time_str: str | None = None,
    request_refund: bool = False,
) -> dict[str, Any]:
    """Shorten the stay check_out, run checkout/turnover if today, and create refund
    approval if requested.
    """
    prop = await propose_early_departure(
        db, hotel_doc, reservation, date_str=date_str, time_str=time_str
    )
    if not prop.get("ok"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=prop.get("error") or "Early departure unavailable.",
        )
    card = prop["card"]
    now = datetime.now(UTC)
    new_co_date = _parse_iso_date(card["new_check_out"], "date")
    new_co_dt = _date_to_utc_dt(new_co_date)
    old_co_label = card["old_check_out_label"]

    from app.table_booking_service import _hotel_now

    hotel_today = _hotel_now(hotel_doc.get("timezone")).date()
    _, _, _, booking_doc = await _resolve_reservation_room_context(db, hotel_doc, reservation)

    res_updates: dict[str, Any] = {
        "check_out": new_co_dt,
        "departure_time": card["departure_time"],
        "updated_at": now,
    }
    if new_co_date == hotel_today:
        res_updates["status"] = "departing"
    await db["reservations"].update_one({"_id": reservation["_id"]}, {"$set": res_updates})

    if booking_doc:
        ci_date = _to_date(booking_doc["check_in"])
        new_nights = max(1, (new_co_date - ci_date).days)
        mod_entry = {
            "type": "early_departure",
            "old_check_out": card["old_check_out"],
            "new_check_out": card["new_check_out"],
            "unused_nights": card["unused_nights"],
            "departure_time": card["departure_time"],
            "at": now.isoformat(),
        }
        await db["bookings"].update_one(
            {"_id": booking_doc["_id"]},
            {
                "$set": {"check_out": new_co_dt, "nights": new_nights, "updated_at": now},
                "$push": {"modifications": mod_entry},
            },
        )

    await record_audit_event(
        db,
        actor_id=guest_id,
        actor_role="guest",
        actor_type="user",
        action="stay.shortened",
        task_id=str(reservation["_id"]),
        status_before=card["old_check_out"],
        status_after=card["new_check_out"],
        note=f"Early departure from {old_co_label} to {card['new_check_out_label']}",
    )

    # If departing today, run the existing checkout flow (sets room dirty + turnover task).
    checkout_res = None
    if new_co_date == hotel_today:
        from app.checkout_feedback_service import perform_checkout

        fresh_res = await db["reservations"].find_one({"_id": reservation["_id"]}) or reservation
        checkout_res = await perform_checkout(
            db,
            hotel_doc,
            fresh_res,
            source="guest_early_departure",
            actor_id=guest_id,
            actor_role="guest",
        )

    settings = await get_booking_settings(db)
    refund_approval_id = None
    if (
        request_refund
        and card["unused_nights"] > 0
        and card["refund_policy"] == "refund_on_request"
    ):
        if settings["early_departure_auto_refund"] and booking_doc:
            from app.payment_service import refund_booking_amount

            await refund_booking_amount(
                db,
                booking_doc,
                amount=card["unused_estimate"],
                reason=(
                    f"Auto-refund for {card['unused_nights']} unused night(s) on early departure"
                ),
                actor_id="system",
                actor_role="system",
            )
        else:
            approval = await create_approval_record(
                db,
                guest_id=guest_id,
                guest_name=str(reservation.get("guest_name") or "Guest"),
                room=str(reservation.get("room_number") or ""),
                tier="normal",
                action_type="stay_modification",
                summary=(
                    "Early departure refund: "
                    f"{card['currency']}"
                    " "
                    f"{card['unused_estimate']:.2f}"
                    " ("
                    f"{card['unused_nights']}"
                    " unused nights)"
                ),
                triggering_rule="stay_modification",
                proposed_by="guest",
                details={
                    "kind": "early_departure_refund",
                    "booking_id": str(booking_doc["_id"]) if booking_doc else None,
                    "booking_code": card["booking_code"],
                    "unused_nights": card["unused_nights"],
                    "refund_amount": card["unused_estimate"],
                    "currency": card["currency"],
                    ("stay_summary"): (
                        "Room "
                        f"{card['room_number']}"
                        " · Shortened "
                        f"{old_co_label}"
                        " -> "
                        f"{card['new_check_out_label']}"
                    ),
                },
            )
            refund_approval_id = approval["id"]

    await _post_guest_chat_note(
        db,
        guest_id,
        (
            "Your check-out date has been updated to "
            f"{card['new_check_out_label']}"
            " ("
            f"{card['departure_time']}"
            ")."
        )
        + (
            " A refund request has been sent to the manager for review."
            if refund_approval_id
            else ""
        ),
    )

    return {
        "ok": True,
        "new_check_out": card["new_check_out"],
        "checked_out_now": checkout_res is not None,
        "refund_approval_id": refund_approval_id,
    }


def _serialize_extension(doc: dict[str, Any]) -> dict[str, Any]:
    """Serialize a stay_extensions document."""
    return {
        "id": str(doc["_id"]),
        "type": doc.get("type", "extension"),
        "booking_code": doc.get("booking_code", ""),
        "room_number": doc.get("room_number", ""),
        "assigned_room_number": doc.get("assigned_room_number", ""),
        "room_type": doc.get("room_type", ""),
        "old_check_out": _to_date(doc["old_check_out"]).isoformat()
        if doc.get("old_check_out")
        else None,
        "new_check_out": _to_date(doc["new_check_out"]).isoformat()
        if doc.get("new_check_out")
        else None,
        "extra_nights": doc.get("extra_nights", 0),
        "room_available": bool(doc.get("room_available", False)),
        "alternative_rooms": doc.get("alternative_rooms", []),
        "price_snapshot": doc.get("price_snapshot"),
        "status": doc.get("status", "pending_approval"),
        "payment_url": doc.get("payment_url"),
        "approval_id": doc.get("approval_id"),
    }
