"""B2 Availability Engine, 15-minute holds, and manager bookings service."""

import hashlib
import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, OperationFailure

from app.config import get_settings
from app.hotel_setup_service import get_hotel_profile
from app.platform import get_hotel_by_id, serialize_hotel
from app.public_service import check_rate_limit
from app.safety import detect_card_number, mask_email, mask_phone
from app.security import create_stay_qr_token, hash_invite_token, seal_token, unseal_token
from app.task_service import parse_object_id, record_audit_event
from app.tenant import TenantDatabase, tenant_db

BLOCKING_ROOM_STATUSES = {"inactive", "out_of_order", "maintenance"}
NON_BLOCKING_RES_STATUSES = {"cancelled", "checked_out", "expired"}


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _generate_booking_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    suffix = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"TMM-{suffix}"


def _parse_iso_date(value: str, field_name: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid {field_name} date. Expected YYYY-MM-DD.",
        ) from exc


def _date_to_utc_dt(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=UTC)


def _format_policy_text(
    free_hours: int,
    late_rule: str = "no_refund",
    late_percent: float = 100.0,
) -> str:
    if late_rule == "first_night_retained":
        late_desc = "First night is retained after the free-cancellation deadline."
    elif late_rule == "percentage_retained":
        late_desc = f"{int(round(late_percent))}% is retained after the free-cancellation deadline."
    else:
        late_desc = "No refund after the free-cancellation deadline."

    if free_hours <= 0:
        return f"Non-refundable once confirmed. {late_desc}"
    return f"Free cancellation up to {free_hours} hours before check-in. {late_desc}"


def _compute_hotel_deadline_utc(
    ci: date, check_in_time: str, tz_name: str, free_hours: int
) -> datetime:
    """Compute free-cancellation deadline in UTC from the hotel's local check-in time."""
    try:
        hh, mm = (int(x) for x in check_in_time.split(":")[:2])
    except Exception:
        hh, mm = 15, 0
    try:
        tz = ZoneInfo((tz_name or "Asia/Dubai").strip())
    except ZoneInfoNotFoundError:
        tz = UTC
    local_ci = datetime(ci.year, ci.month, ci.day, hh, mm, tzinfo=tz)
    return (local_ci - timedelta(hours=free_hours)).astimezone(UTC)


def _compute_price_snapshot(
    nightly_rate: float, nights: int, currency: str, settings: dict[str, Any]
) -> dict[str, Any]:
    subtotal = round(nightly_rate * nights, 2)
    tax_breakdown: list[dict[str, Any]] = []
    tax_total = 0.0
    for line in settings.get("tax_lines") or []:
        pct = float(line.get("percent") or 0.0)
        amt = round(subtotal * (pct / 100.0), 2)
        tax_total += amt
        tax_breakdown.append(
            {"name": str(line.get("name") or "Tax"), "percent": pct, "amount": amt}
        )

    fee_name = str(settings.get("per_night_fee_name") or "").strip()
    fee_per_night = float(settings.get("per_night_fee_amount") or 0.0)
    per_night_fee_total = round(fee_per_night * nights, 2) if fee_per_night > 0 else 0.0
    total = round(subtotal + tax_total + per_night_fee_total, 2)

    return {
        "currency": currency,
        "nightly_rate": round(nightly_rate, 2),
        "nights": nights,
        "subtotal": subtotal,
        "tax_lines": tax_breakdown,
        "per_night_fee": (
            {
                "name": fee_name or "Per-night fee",
                "amount_per_night": round(fee_per_night, 2),
                "total_amount": per_night_fee_total,
            }
            if fee_per_night > 0
            else None
        ),
        "total": total,
    }


def _utc_iso(value: Any) -> str | None:
    """Serialize a MongoDB datetime as an explicit UTC ISO-8601 string."""
    if not isinstance(value, datetime):
        return None
    dt = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return dt.isoformat()


def _serialize_booking(doc: dict[str, Any], *, mask_contact: bool = False) -> dict[str, Any]:
    now = datetime.now(UTC)
    deadline = doc.get("policy_snapshot", {}).get("free_cancellation_deadline")
    if isinstance(deadline, str):
        try:
            deadline_dt = datetime.fromisoformat(deadline)
        except ValueError:
            deadline_dt = None
    else:
        deadline_dt = deadline

    is_late = bool(deadline_dt and now > deadline_dt.replace(tzinfo=UTC)) if deadline_dt else False
    email_val = str(doc.get("guest_email") or "")
    phone_val = str(doc.get("guest_phone") or "")

    return {
        "id": str(doc["_id"]),
        "code": doc.get("code", ""),
        "status": doc.get("status", "held"),
        "room_type": doc.get("room_type", ""),
        "room_number": doc.get("room_number", ""),
        "check_in": doc["check_in"].date().isoformat()
        if isinstance(doc.get("check_in"), datetime)
        else str(doc.get("check_in") or ""),
        "check_out": doc["check_out"].date().isoformat()
        if isinstance(doc.get("check_out"), datetime)
        else str(doc.get("check_out") or ""),
        "nights": int(doc.get("nights") or 1),
        "adults": int(doc.get("adults") or 1),
        "children": int(doc.get("children") or 0),
        "guest_name": doc.get("guest_name", ""),
        "guest_email": mask_email(email_val) if mask_contact else email_val,
        "guest_phone": mask_phone(phone_val) if mask_contact else phone_val,
        "arrival_time": doc.get("arrival_time"),
        "special_requests": doc.get("special_requests", ""),
        "price_snapshot": doc.get("price_snapshot") or {},
        "policy_snapshot": doc.get("policy_snapshot") or {},
        "hold_expires_at": _utc_iso(doc.get("hold_expires_at")),
        "confirmed_at": _utc_iso(doc.get("confirmed_at")),
        "cancelled_at": _utc_iso(doc.get("cancelled_at")),
        "expired_at": _utc_iso(doc.get("expired_at")),
        "cancel_reason": doc.get("cancel_reason"),
        "late_cancellation": bool(doc.get("late_cancellation", False)),
        "would_be_late_cancellation": is_late,
        "payment_status": doc.get("payment_status"),
        "payment_method": doc.get("payment_method"),
        "source": doc.get("source", "web"),
        "concierge_session_id": doc.get("concierge_session_id"),
        "preferences": doc.get("preferences") or {},
        "preference_results": doc.get("preference_results") or {},
        "modifications": doc.get("modifications") or [],
        "created_at": _utc_iso(doc.get("created_at")),
    }


# ── Manager: Booking Settings ───────────────────────────────────────────────


async def get_booking_settings(db: TenantDatabase) -> dict[str, Any]:
    """Return per-hotel booking settings (no hidden taxes or fees)."""
    doc = await db["settings"].find_one({"key": "booking_settings"}) or {}
    return {
        "hold_minutes": int(doc.get("hold_minutes") or 15),
        "free_cancellation_hours": int(doc["free_cancellation_hours"])
        if doc.get("free_cancellation_hours") is not None
        else 48,
        "tax_lines": [
            {"name": str(t.get("name") or ""), "percent": float(t.get("percent") or 0.0)}
            for t in (doc.get("tax_lines") or [])
        ],
        "per_night_fee_name": str(doc.get("per_night_fee_name") or ""),
        "per_night_fee_amount": float(doc.get("per_night_fee_amount") or 0.0),
        "min_nights": int(doc.get("min_nights") or 1),
        "max_nights": int(doc.get("max_nights") or 30),
        "max_days_ahead": int(doc.get("max_days_ahead") or 365),
        "max_adults": int(doc.get("max_adults") or 6),
        "max_children": int(doc["max_children"]) if doc.get("max_children") is not None else 4,
        "late_cancellation_rule": str(doc.get("late_cancellation_rule") or "no_refund"),
        "late_cancellation_percent": float(
            doc["late_cancellation_percent"]
            if doc.get("late_cancellation_percent") is not None
            else 100.0
        ),
        "auto_approve_extensions": bool(doc.get("auto_approve_extensions", False)),
        "extension_payment_expiry_minutes": int(doc.get("extension_payment_expiry_minutes") or 120),
        "early_departure_refund_policy": str(
            doc.get("early_departure_refund_policy") or "non_refundable"
        ),
        "early_departure_auto_refund": bool(doc.get("early_departure_auto_refund", False)),
    }


async def update_booking_settings(
    db: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    """Save per-hotel booking settings and audit."""
    if payload["min_nights"] > payload["max_nights"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="min_nights cannot exceed max_nights",
        )
    update_doc = {
        "key": "booking_settings",
        "hold_minutes": int(payload["hold_minutes"]),
        "free_cancellation_hours": int(payload["free_cancellation_hours"]),
        "tax_lines": [
            {"name": str(t["name"]).strip(), "percent": float(t["percent"])}
            for t in (payload.get("tax_lines") or [])
        ],
        "per_night_fee_name": str(payload.get("per_night_fee_name") or "").strip(),
        "per_night_fee_amount": float(payload.get("per_night_fee_amount") or 0.0),
        "min_nights": int(payload["min_nights"]),
        "max_nights": int(payload["max_nights"]),
        "max_days_ahead": int(payload["max_days_ahead"]),
        "max_adults": int(payload["max_adults"]),
        "max_children": int(payload["max_children"]),
        "late_cancellation_rule": str(payload.get("late_cancellation_rule") or "no_refund"),
        "late_cancellation_percent": float(
            payload["late_cancellation_percent"]
            if payload.get("late_cancellation_percent") is not None
            else 100.0
        ),
        "auto_approve_extensions": bool(payload.get("auto_approve_extensions", False)),
        "extension_payment_expiry_minutes": int(
            payload.get("extension_payment_expiry_minutes") or 120
        ),
        "early_departure_refund_policy": str(
            payload.get("early_departure_refund_policy") or "non_refundable"
        ),
        "early_departure_auto_refund": bool(payload.get("early_departure_auto_refund", False)),
        "updated_at": datetime.now(UTC),
    }
    await db["settings"].update_one({"key": "booking_settings"}, {"$set": update_doc}, upsert=True)
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="booking_settings.updated",
        task_id=db.hotel_id,
        note=f"hold={update_doc['hold_minutes']}m",
    )
    return await get_booking_settings(db)


# ── Hold Expiry ─────────────────────────────────────────────────────────────


async def expire_stale_holds(db: TenantDatabase) -> int:
    """Release expired holds in bookings so they never block rooms."""
    now = datetime.now(UTC)
    stale = (
        await db["bookings"]
        .find({"status": "held", "hold_expires_at": {"$lte": now}})
        .to_list(length=200)
    )
    count = 0
    for doc in stale:
        res = await db["bookings"].update_one(
            {"_id": doc["_id"], "status": "held"},
            {"$set": {"status": "expired", "expired_at": now, "updated_at": now}},
        )
        if res.modified_count:
            count += 1
            await record_audit_event(
                db,
                actor_id="system",
                actor_role="system",
                actor_type="system",
                action="booking.expired",
                task_id=str(doc["_id"]),
                note=(
                    "Hold "
                    f"{doc.get('code')}"
                    " expired ("
                    f"{mask_email(str(doc.get('guest_email') or ''))}"
                    ")"
                ),
            )
    return count


# ── Availability Engine ─────────────────────────────────────────────────────


async def _find_free_rooms_by_type(
    tdb: TenantDatabase,
    start_dt: datetime,
    end_dt: datetime,
    *,
    session: Any = None,
) -> dict[str, list[str]]:
    """Return {room_type_name: [free_room_number, ...]} for [start_dt, end_dt)."""
    now = datetime.now(UTC)
    rooms = (
        await tdb["rooms"]
        .find(
            {"status": {"$nin": list(BLOCKING_ROOM_STATUSES)}},
            session=session,
        )
        .to_list(length=2000)
    )

    overlapping_res = (
        await tdb["reservations"]
        .find(
            {
                "status": {"$nin": list(NON_BLOCKING_RES_STATUSES)},
                "check_in": {"$lt": end_dt},
                "check_out": {"$gt": start_dt},
            },
            {"room_number": 1},
            session=session,
        )
        .to_list(length=2000)
    )

    overlapping_holds = (
        await tdb["bookings"]
        .find(
            {
                "status": "held",
                "hold_expires_at": {"$gt": now},
                "check_in": {"$lt": end_dt},
                "check_out": {"$gt": start_dt},
            },
            {"room_number": 1},
            session=session,
        )
        .to_list(length=2000)
    )

    blocked_numbers = {
        str(r.get("room_number")) for r in overlapping_res if r.get("room_number")
    } | {str(b.get("room_number")) for b in overlapping_holds if b.get("room_number")}

    free_by_type: dict[str, list[str]] = {}
    for rm in rooms:
        num = str(rm.get("number") or "")
        rtype = str(rm.get("type") or "")
        if num and rtype and num not in blocked_numbers:
            free_by_type.setdefault(rtype, []).append(num)
    for rlist in free_by_type.values():
        rlist.sort()
    return free_by_type


def _hotel_today(profile: dict[str, Any]) -> date:
    try:
        zone = ZoneInfo(profile.get("timezone") or "UTC")
    except ZoneInfoNotFoundError:
        zone = UTC
    return datetime.now(zone).date()


def _validate_search_dates(
    check_in_str: str,
    check_out_str: str,
    adults: int,
    children: int,
    settings: dict[str, Any],
    *,
    today_override: date | None = None,
) -> tuple[date, date, int]:
    ci = _parse_iso_date(check_in_str, "check_in")
    co = _parse_iso_date(check_out_str, "check_out")
    today = today_override or datetime.now(UTC).date()

    if ci < today:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Check-in date cannot be in the past.",
        )
    if co <= ci:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Check-out date must be after check-in date.",
        )
    nights = (co - ci).days
    if nights < settings["min_nights"] or nights > settings["max_nights"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Stay length must be between "
                f"{settings['min_nights']}"
                " and "
                f"{settings['max_nights']}"
                " nights."
            ),
        )
    if (ci - today).days > settings["max_days_ahead"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Check-in cannot be more than {settings['max_days_ahead']} days ahead.",
        )
    if adults < 1 or adults > settings["max_adults"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Adults must be between 1 and {settings['max_adults']}.",
        )
    if children < 0 or children > settings["max_children"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Children must be between 0 and {settings['max_children']}.",
        )
    return ci, co, nights


async def search_availability(
    tdb: TenantDatabase,
    hotel_id: str,
    *,
    check_in_str: str,
    check_out_str: str,
    adults: int,
    children: int,
    today_override: date | None = None,
) -> dict[str, Any]:
    """Single availability engine used by public search, hold creation, and Ask Tamam."""
    await expire_stale_holds(tdb)
    settings = await get_booking_settings(tdb)
    profile = await get_hotel_profile(tdb, hotel_id)
    currency = str(profile.get("currency") or "AED")

    ci, co, nights = _validate_search_dates(
        check_in_str,
        check_out_str,
        adults,
        children,
        settings,
        today_override=today_override or _hotel_today(profile),
    )
    start_dt = _date_to_utc_dt(ci)
    end_dt = _date_to_utc_dt(co)

    free_by_type = await _find_free_rooms_by_type(tdb, start_dt, end_dt)
    room_types = (
        await tdb["room_types"]
        .find({}, sort=[("nightly_rate", 1), ("rate_per_night", 1), ("name", 1)])
        .to_list(length=100)
    )

    total_guests = adults + children
    items: list[dict[str, Any]] = []
    for rt in room_types:
        name = str(rt.get("name") or "")
        capacity = int(rt.get("capacity") or 2)
        raw_rate = (
            rt.get("nightly_rate")
            if rt.get("nightly_rate") is not None
            else rt.get("rate_per_night")
        )
        rate = float(raw_rate or 0.0)
        free_count = len(free_by_type.get(name, []))
        fits = capacity >= total_guests
        pricing = _compute_price_snapshot(rate, nights, currency, settings)
        items.append(
            {
                "id": str(rt["_id"]),
                "name": name,
                "description": rt.get("description", ""),
                "capacity": capacity,
                "bed": rt.get("bed_type", ""),
                "amenities": rt.get("amenities") or [],
                "photos": [str(pid) for pid in (rt.get("photos") or [])],
                "fits_guests": fits,
                "free_count": free_count if fits else 0,
                "available": fits and free_count > 0 and rate > 0,
                **pricing,
            }
        )

    return {
        "check_in": ci.isoformat(),
        "check_out": co.isoformat(),
        "nights": nights,
        "adults": adults,
        "children": children,
        "currency": currency,
        "hold_minutes": settings["hold_minutes"],
        "cancellation_policy_text": _format_policy_text(
            settings["free_cancellation_hours"],
            settings["late_cancellation_rule"],
            settings["late_cancellation_percent"],
        ),
        "room_types": items,
    }


# ── Hold, Confirm, Cancel ───────────────────────────────────────────────────


async def evaluate_room_preferences(
    tdb: TenantDatabase,
    free_numbers: list[str],
    preferences: dict[str, Any] | None,
    *,
    session: Any = None,
) -> tuple[str, dict[str, str]]:
    """Pick the best-matching free room for requested preferences and report what can be honored."""
    prefs = {
        k: bool(v)
        for k, v in (preferences or {}).items()
        if k in ("high_floor", "connecting", "accessible") and v
    }
    if not free_numbers:
        return "", {}
    room_docs = (
        await tdb["rooms"]
        .find({"number": {"$in": free_numbers}}, session=session)
        .to_list(length=500)
    )
    by_num = {str(r.get("number")): r for r in room_docs}

    def _score(num: str) -> tuple[int, dict[str, str]]:
        rm = by_num.get(num) or {}
        floor = int(rm.get("floor") or 1)
        has_conn = bool((rm.get("connecting_room") or "").strip())
        is_acc = bool(rm.get("accessible", False) or floor <= 1)
        score = 0
        res: dict[str, str] = {}
        if prefs.get("high_floor"):
            ok = floor >= 3
            score += 1 if ok else 0
            res["high_floor"] = "honored" if ok else "unmet"
        if prefs.get("connecting"):
            score += 1 if has_conn else 0
            res["connecting"] = "honored" if has_conn else "unmet"
        if prefs.get("accessible"):
            score += 1 if is_acc else 0
            res["accessible"] = "honored" if is_acc else "unmet"
        return score, res

    best_num = free_numbers[0]
    best_score = -1
    best_res: dict[str, str] = {}
    for num in free_numbers:
        sc, res = _score(num)
        if sc > best_score:
            best_score = sc
            best_num = num
            best_res = res
    return best_num, best_res


async def create_booking_hold(
    raw_db: AsyncDatabase,
    tdb: TenantDatabase,
    hotel_id: str,
    payload: dict[str, Any],
    *,
    client_ip: str,
) -> dict[str, Any]:
    """Atomically reserve one free room for hold_minutes inside a MongoDB transaction."""
    if str(payload.get("website") or "").strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid submission")

    for field in ("name", "phone", "special_requests", "arrival_time"):
        val = str(payload.get(field) or "")
        if val and detect_card_number(val):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Payment card numbers are never accepted here.",
            )

    check_rate_limit(f"hold:ip:{client_ip}", limit=6, window_seconds=60)
    await expire_stale_holds(tdb)

    settings = await get_booking_settings(tdb)
    profile = await get_hotel_profile(tdb, hotel_id)
    currency = str(profile.get("currency") or "AED")
    ci, co, nights = _validate_search_dates(
        payload["check_in"],
        payload["check_out"],
        int(payload["adults"]),
        int(payload["children"]),
        settings,
        today_override=_hotel_today(profile),
    )
    start_dt = _date_to_utc_dt(ci)
    end_dt = _date_to_utc_dt(co)

    email = str(payload["email"]).strip().lower()
    now = datetime.now(UTC)

    # Abuse guards: 1 active hold per email, 3 active holds per IP
    email_holds = await tdb["bookings"].count_documents(
        {"status": "held", "hold_expires_at": {"$gt": now}, "guest_email": email}
    )
    if email_holds >= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have an active room hold. Please confirm or cancel it first.",
        )
    ip_holds = await tdb["bookings"].count_documents(
        {"status": "held", "hold_expires_at": {"$gt": now}, "client_ip": client_ip}
    )
    if ip_holds >= 3:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum active holds reached from this network.",
        )

    concierge_session_id = (payload.get("concierge_session_id") or "").strip() or None
    if concierge_session_id:
        sess_holds = await tdb["bookings"].count_documents(
            {
                "status": "held",
                "hold_expires_at": {"$gt": now},
                "concierge_session_id": concierge_session_id,
            }
        )
        if sess_holds >= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="You already have an active hold in this chat session.",
            )

    room_type_name = str(payload["room_type"]).strip()
    rt_doc = await tdb["room_types"].find_one({"name": room_type_name})
    if rt_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room type not found")
    if int(rt_doc.get("capacity") or 2) < int(payload["adults"]) + int(payload["children"]):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Selected room type cannot accommodate the requested guest count.",
        )
    raw_rate = (
        rt_doc.get("nightly_rate")
        if rt_doc.get("nightly_rate") is not None
        else rt_doc.get("rate_per_night")
    )
    nightly_rate = float(raw_rate or 0.0)
    if nightly_rate <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This room type is not yet configured for online holds.",
        )

    price_snapshot = _compute_price_snapshot(nightly_rate, nights, currency, settings)
    _date_to_utc_dt(ci)
    free_hours = int(settings["free_cancellation_hours"])
    late_rule = str(settings.get("late_cancellation_rule") or "no_refund")
    late_pct = float(settings.get("late_cancellation_percent") or 100.0)
    deadline_dt = _compute_hotel_deadline_utc(
        ci,
        str(profile.get("check_in_time") or "15:00"),
        str(profile.get("timezone") or "Asia/Dubai"),
        free_hours,
    )
    policy_snapshot = {
        "free_cancellation_hours": free_hours,
        "free_cancellation_deadline": deadline_dt.isoformat(),
        "late_cancellation_rule": late_rule,
        "late_cancellation_percent": late_pct,
        "policy_text": _format_policy_text(free_hours, late_rule, late_pct),
    }

    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    manage_token = secrets.token_urlsafe(32)
    manage_token_hash = hash_invite_token(manage_token)
    manage_token_enc = seal_token(manage_token)
    code = _generate_booking_code()
    hold_expires_at = now + timedelta(minutes=int(settings["hold_minutes"]))

    async def _insert_in_tx(session: Any = None) -> dict[str, Any]:
        free_by_type = await _find_free_rooms_by_type(tdb, start_dt, end_dt, session=session)
        free_rooms = free_by_type.get(room_type_name, [])
        if not free_rooms:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Sorry, this room type is sold out for the selected dates.",
            )
        picked_room, pref_results = await evaluate_room_preferences(
            tdb, free_rooms, payload.get("preferences"), session=session
        )
        doc = {
            "code": code,
            "token_hash": token_hash,
            "manage_token_hash": manage_token_hash,
            "manage_token_enc": manage_token_enc,
            "guest_language": str(payload.get("language") or "en"),
            "source": "concierge" if payload.get("source") == "concierge" else "web",
            "concierge_session_id": concierge_session_id,
            "preferences": {k: bool(v) for k, v in (payload.get("preferences") or {}).items() if v},
            "preference_results": pref_results,
            "status": "held",
            "room_type": room_type_name,
            "room_number": picked_room,
            "hold_dates": [start_dt + timedelta(days=i) for i in range(nights)],
            "check_in": start_dt,
            "check_out": end_dt,
            "nights": nights,
            "adults": int(payload["adults"]),
            "children": int(payload["children"]),
            "guest_name": str(payload["name"]).strip(),
            "guest_email": email,
            "guest_phone": str(payload["phone"]).strip(),
            "arrival_time": (payload.get("arrival_time") or "").strip() or None,
            "special_requests": str(payload.get("special_requests") or "").strip(),
            "consent": True,
            "client_ip": client_ip,
            "price_snapshot": price_snapshot,
            "policy_snapshot": policy_snapshot,
            "hold_expires_at": hold_expires_at,
            "created_at": now,
            "updated_at": now,
        }
        try:
            res = await tdb["bookings"].insert_one(doc, session=session)
        except DuplicateKeyError as exc:
            if "hold_dates" not in (exc.details or {}).get("keyPattern", {}):
                raise
            raise HTTPException(409, "Room just taken. Please refresh availability.") from exc
        doc["_id"] = res.inserted_id
        return doc

    client = raw_db.client
    try:
        async with client.start_session() as session:
            async with await session.start_transaction():
                booking_doc = await _insert_in_tx(session=session)
    except OperationFailure as exc:
        # Standalone Mongo fallback if transactions are unavailable in local dev
        if "Transaction numbers" in str(exc) or exc.code in (20, 263):
            booking_doc = await _insert_in_tx(session=None)
        else:
            raise

    await record_audit_event(
        tdb,
        actor_id="visitor",
        actor_role="guest",
        actor_type="user",
        action="booking.held",
        task_id=str(booking_doc["_id"]),
        note=(
            "Held "
            f"{room_type_name}"
            " room "
            f"{booking_doc['room_number']}"
            " ("
            f"{code}"
            ") for "
            f"{mask_email(email)}"
        ),
    )
    return {
        "booking": _serialize_booking(booking_doc),
        "booking_token": raw_token,
        "hold_expires_at": hold_expires_at.isoformat(),
    }


async def _resolve_booking_by_token(
    raw_db: AsyncDatabase, raw_token: str
) -> tuple[dict[str, Any], TenantDatabase, dict[str, Any]]:
    token_hash = _hash_token(raw_token)
    doc = await raw_db["bookings"].find_one({"token_hash": token_hash})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    hotel_id = str(doc.get("hotel_id") or "")
    hotel_doc = await get_hotel_by_id(raw_db, hotel_id)
    if hotel_doc is None or hotel_doc.get("status") != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    from app.platform import resolve_hotel_modules

    if not resolve_hotel_modules(hotel_doc)["booking"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    tdb = tenant_db(raw_db, hotel_id)
    await expire_stale_holds(tdb)
    fresh = await tdb["bookings"].find_one({"_id": doc["_id"]})
    return fresh, tdb, serialize_hotel(hotel_doc)


async def get_public_booking_by_token(raw_db: AsyncDatabase, raw_token: str) -> dict[str, Any]:
    """Return booking summary, hotel info, and payment context for /public/bookings/{token}."""
    from app.payment_service import get_booking_payment_context

    doc, tdb, hotel = await _resolve_booking_by_token(raw_db, raw_token)
    profile = await get_hotel_profile(tdb, hotel["id"])
    pay_ctx = await get_booking_payment_context(tdb, doc)
    stay_token: str | None = None
    if doc.get("status") == "confirmed" and doc.get("reservation_id"):
        try:
            res_doc = await tdb["reservations"].find_one(
                {"_id": ObjectId(str(doc["reservation_id"]))}
            )
        except InvalidId:
            res_doc = None
        if res_doc is not None:
            res_id = str(res_doc["_id"])
            nonce = str(res_doc.get("stay_nonce") or res_id)
            stay_token = create_stay_qr_token(res_id, nonce)
    return {
        "booking": _serialize_booking(doc),
        "stay_token": stay_token,
        "hotel": {
            "name": profile.get("name", hotel["name"]),
            "slug": hotel["slug"],
            "city": profile.get("city", ""),
            "address": profile.get("address", ""),
            "currency": profile.get("currency", "AED"),
            "check_in_time": profile.get("check_in_time", "15:00"),
            "check_out_time": profile.get("check_out_time", "12:00"),
        },
        **pay_ctx,
    }


async def cancel_public_booking(
    raw_db: AsyncDatabase, raw_token: str, *, reason: str = ""
) -> dict[str, Any]:
    "Idempotently cancel a held or confirmed booking, flagging late cancellation if past deadline."
    doc, tdb, _ = await _resolve_booking_by_token(raw_db, raw_token)
    if doc["status"] == "cancelled":
        return await get_public_booking_by_token(raw_db, raw_token)
    if doc["status"] not in ("held", "confirmed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel booking in status '{doc['status']}'.",
        )

    now = datetime.now(UTC)
    deadline_str = (doc.get("policy_snapshot") or {}).get("free_cancellation_deadline")
    late = False
    if deadline_str:
        try:
            late = now > datetime.fromisoformat(str(deadline_str)).replace(tzinfo=UTC)
        except ValueError:
            late = False

    await tdb["bookings"].update_one(
        {"_id": doc["_id"]},
        {
            "$set": {
                "status": "cancelled",
                "cancelled_at": now,
                "cancel_reason": reason.strip()
                or ("Late cancellation by guest" if late else "Cancelled by guest"),
                "late_cancellation": late,
                "updated_at": now,
            }
        },
    )
    if doc.get("reservation_id"):
        try:
            await tdb["reservations"].update_one(
                {"_id": ObjectId(str(doc["reservation_id"]))},
                {"$set": {"status": "cancelled", "updated_at": now}},
            )
        except InvalidId:
            pass

    await record_audit_event(
        tdb,
        actor_id="visitor",
        actor_role="guest",
        actor_type="user",
        action="booking.cancelled",
        task_id=str(doc["_id"]),
        note=f"Cancelled {doc['code']} (late={late}) for {mask_email(doc['guest_email'])}",
    )
    if not late and doc.get("payment_status") == "paid":
        from app.payment_service import refund_booking_payment_auto

        await refund_booking_payment_auto(
            tdb, doc, reason=reason.strip() or "Free-window cancellation by guest"
        )
    return await get_public_booking_by_token(raw_db, raw_token)


# ── B4: Booking Management (/b/:token), Refund Quote, Emails & Links ────────


def _get_or_create_manage_token_urls(
    booking_doc: dict[str, Any], res_doc: dict[str, Any] | None
) -> tuple[str, str | None]:
    """Return (manage_url, stay_url) from APP_BASE_URL."""
    base = get_settings().app_base_url.strip().rstrip("/") or "http://localhost:5173"
    manage_tok = ""
    if booking_doc.get("manage_token_enc"):
        try:
            manage_tok = unseal_token(str(booking_doc["manage_token_enc"]))
        except Exception:
            manage_tok = ""
    manage_url = f"{base}/b/{manage_tok}" if manage_tok else f"{base}/"
    stay_url: str | None = None
    if res_doc is not None:
        res_id = str(res_doc["_id"])
        nonce = str(res_doc.get("stay_nonce") or res_id)
        stay_tok = create_stay_qr_token(res_id, nonce)
        stay_url = f"{base}/s/{stay_tok}"
    return manage_url, stay_url


async def compute_refund_quote(
    tdb: TenantDatabase, booking_doc: dict[str, Any], payment_doc: dict[str, Any] | None
) -> dict[str, Any]:
    """Compute exact refund amount right now from frozen policy snapshot and reservation state."""
    now = datetime.now(UTC)
    res_doc = None
    if booking_doc.get("reservation_id"):
        try:
            res_doc = await tdb["reservations"].find_one(
                {"_id": ObjectId(str(booking_doc["reservation_id"]))}
            )
        except InvalidId:
            res_doc = None

    can_cancel = booking_doc.get("status") in ("held", "confirmed")
    cannot_reason: str | None = None
    if res_doc and res_doc.get("status") in ("in_house", "departing", "checked_out"):
        can_cancel = False
        cannot_reason = "Cannot cancel after check-in."
    elif booking_doc.get("status") in ("cancelled", "expired"):
        can_cancel = False
        cannot_reason = f"Booking is already {booking_doc.get('status')}."

    policy = booking_doc.get("policy_snapshot") or {}
    deadline_str = policy.get("free_cancellation_deadline")
    is_late = False
    if deadline_str:
        try:
            dt = datetime.fromisoformat(str(deadline_str))
            dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
            is_late = now > dt
        except ValueError:
            is_late = False

    paid_amount = 0.0
    currency = str((booking_doc.get("price_snapshot") or {}).get("currency") or "AED")
    if payment_doc and payment_doc.get("status") == "paid":
        paid_amount = max(
            0.0,
            float(payment_doc.get("amount") or 0.0)
            - float(payment_doc.get("refunded_amount") or 0.0),
        )
        currency = str(payment_doc.get("currency") or currency)

    rule = str(policy.get("late_cancellation_rule") or "no_refund")
    late_pct = float(
        policy.get("late_cancellation_percent")
        if policy.get("late_cancellation_percent") is not None
        else 100.0
    )
    nights = max(1, int(booking_doc.get("nights") or 1))

    if paid_amount <= 0:
        refund_amount = 0.0
    elif not is_late:
        refund_amount = round(paid_amount, 2)
    elif rule == "first_night_retained":
        retained = round(paid_amount / nights, 2)
        refund_amount = max(0.0, round(paid_amount - retained, 2))
    elif rule == "percentage_retained":
        retained = round(paid_amount * (late_pct / 100.0), 2)
        refund_amount = max(0.0, round(paid_amount - retained, 2))
    else:
        refund_amount = 0.0

    return {
        "can_cancel": can_cancel,
        "cannot_cancel_reason": cannot_reason,
        "is_late": is_late,
        "paid_amount": round(paid_amount, 2),
        "refund_amount": refund_amount,
        "currency": currency,
        "rule": rule,
        "deadline": deadline_str,
        "policy_text": str(policy.get("policy_text") or ""),
    }


async def dispatch_booking_email(
    tdb: TenantDatabase,
    hotel_id: str,
    booking_doc: dict[str, Any],
    *,
    email_type: str,
    payment_doc: dict[str, Any] | None = None,
    refund_amount_str: str | None = None,
    include_ics: bool = False,
) -> str:
    """Build hotel-localized email content and queue background delivery."""
    from app.email_service import build_ics_bytes, queue_booking_email

    profile = await get_hotel_profile(tdb, hotel_id)
    res_doc = None
    if booking_doc.get("reservation_id"):
        try:
            res_doc = await tdb["reservations"].find_one(
                {"_id": ObjectId(str(booking_doc["reservation_id"]))}
            )
        except InvalidId:
            res_doc = None

    manage_url, stay_url = _get_or_create_manage_token_urls(booking_doc, res_doc)
    hotel_name = str(profile.get("name") or "Hotel")
    hotel_addr = ", ".join(
        p for p in (profile.get("address"), profile.get("city"), profile.get("country")) if p
    )
    hotel_phone = str(profile.get("phone") or "")
    hotel_tz = str(profile.get("timezone") or "Asia/Dubai")
    ci_time = str(profile.get("check_in_time") or "15:00")
    co_time = str(profile.get("check_out_time") or "12:00")

    amount_paid_str = None
    payment_ref = None
    if payment_doc:
        amount_paid_str = (
            f"{payment_doc.get('currency', 'INR')} {float(payment_doc.get('amount') or 0):,.2f}"
        )
        payment_ref = str(payment_doc.get("provider_ref") or payment_doc.get("link_id") or "")

    ics_bytes = None
    if include_ics:
        ci_str = (
            booking_doc["check_in"].date().isoformat()
            if isinstance(booking_doc.get("check_in"), datetime)
            else str(booking_doc.get("check_in") or "")
        )
        co_str = (
            booking_doc["check_out"].date().isoformat()
            if isinstance(booking_doc.get("check_out"), datetime)
            else str(booking_doc.get("check_out") or "")
        )
        ics_bytes = build_ics_bytes(
            booking_code=str(booking_doc.get("code") or ""),
            hotel_name=hotel_name,
            hotel_address=hotel_addr,
            room_type=str(booking_doc.get("room_type") or ""),
            check_in_date=ci_str,
            check_out_date=co_str,
            check_in_time=ci_time,
            check_out_time=co_time,
            manage_url=manage_url,
        )

    return await queue_booking_email(
        tdb,
        booking_doc=booking_doc,
        email_type=email_type,
        hotel_name=hotel_name,
        hotel_address=hotel_addr,
        hotel_phone=hotel_phone,
        hotel_timezone=hotel_tz,
        check_in_time=ci_time,
        check_out_time=co_time,
        manage_url=manage_url,
        stay_url=stay_url,
        amount_paid_str=amount_paid_str,
        payment_ref=payment_ref,
        refund_amount_str=refund_amount_str,
        ics_bytes=ics_bytes,
    )


async def _resolve_booking_by_manage_token(
    raw_db: AsyncDatabase, raw_token: str
) -> tuple[dict[str, Any], TenantDatabase, dict[str, Any]]:
    token_hash = hash_invite_token(raw_token)
    doc = await raw_db["bookings"].find_one({"manage_token_hash": token_hash})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    hotel_id = str(doc.get("hotel_id") or "")
    hotel_doc = await get_hotel_by_id(raw_db, hotel_id)
    if hotel_doc is None or hotel_doc.get("status") != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    from app.platform import resolve_hotel_modules

    if not resolve_hotel_modules(hotel_doc)["booking"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    tdb = tenant_db(raw_db, hotel_id)
    await expire_stale_holds(tdb)
    fresh = await tdb["bookings"].find_one({"_id": doc["_id"]})
    if fresh is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    return fresh, tdb, serialize_hotel(hotel_doc)


async def get_manage_booking_payload(raw_db: AsyncDatabase, raw_token: str) -> dict[str, Any]:
    "Return full booking management summary, timeline, refund quote, and stay link for /b/:token."
    from app.payment_service import serialize_payment

    doc, tdb, hotel = await _resolve_booking_by_manage_token(raw_db, raw_token)
    profile = await get_hotel_profile(tdb, hotel["id"])
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": str(doc["_id"])}, sort=[("created_at", -1)]
    )
    res_doc = None
    if doc.get("reservation_id"):
        try:
            res_doc = await tdb["reservations"].find_one(
                {"_id": ObjectId(str(doc["reservation_id"]))}
            )
        except InvalidId:
            res_doc = None

    _, stay_url = _get_or_create_manage_token_urls(doc, res_doc)
    refund_quote = await compute_refund_quote(tdb, doc, payment_doc)
    return {
        "booking": _serialize_booking(doc),
        "hotel": {
            "name": profile.get("name", hotel["name"]),
            "slug": hotel["slug"],
            "address": profile.get("address", ""),
            "city": profile.get("city", ""),
            "country": profile.get("country", ""),
            "phone": profile.get("phone", ""),
            "timezone": profile.get("timezone", "Asia/Dubai"),
            "check_in_time": profile.get("check_in_time", "15:00"),
            "check_out_time": profile.get("check_out_time", "12:00"),
        },
        "payment": serialize_payment(payment_doc, mask_provider_ref=True) if payment_doc else None,
        "refund_quote": refund_quote,
        "stay_url": stay_url,
    }


async def get_manage_booking_ics(raw_db: AsyncDatabase, raw_token: str) -> tuple[bytes, str]:
    """Build .ics calendar file for /public/manage/{token}/ics."""
    from app.email_service import build_ics_bytes

    doc, tdb, hotel = await _resolve_booking_by_manage_token(raw_db, raw_token)
    profile = await get_hotel_profile(tdb, hotel["id"])
    manage_url, _ = _get_or_create_manage_token_urls(doc, None)
    ci_str = (
        doc["check_in"].date().isoformat()
        if isinstance(doc.get("check_in"), datetime)
        else str(doc.get("check_in") or "")
    )
    co_str = (
        doc["check_out"].date().isoformat()
        if isinstance(doc.get("check_out"), datetime)
        else str(doc.get("check_out") or "")
    )
    ics = build_ics_bytes(
        booking_code=str(doc.get("code") or ""),
        hotel_name=str(profile.get("name", hotel["name"])),
        hotel_address=str(profile.get("address") or profile.get("city") or ""),
        room_type=str(doc.get("room_type") or ""),
        check_in_date=ci_str,
        check_out_date=co_str,
        check_in_time=str(profile.get("check_in_time") or "15:00"),
        check_out_time=str(profile.get("check_out_time") or "12:00"),
        manage_url=manage_url,
    )
    return ics, f"{doc.get('code', 'booking')}.ics"


async def resend_manage_confirmation(raw_db: AsyncDatabase, raw_token: str) -> dict[str, str]:
    """Rate-limited confirmation email resend from /b/:token."""
    doc, tdb, hotel = await _resolve_booking_by_manage_token(raw_db, raw_token)
    if doc.get("status") != "confirmed" or doc.get("payment_status") != "paid":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Confirmation email is only available after verified payment.",
        )
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": str(doc["_id"]), "status": "paid"}, sort=[("created_at", -1)]
    )
    delivery = await dispatch_booking_email(
        tdb,
        hotel["id"],
        doc,
        email_type="booking_confirmed",
        payment_doc=payment_doc,
        include_ics=True,
    )
    return {"status": delivery}


async def cancel_manage_booking(
    raw_db: AsyncDatabase, raw_token: str, *, reason: str = ""
) -> dict[str, Any]:
    """Idempotently cancel from /b/:token, compute policy refund, refund via adapter, and
    email guest.
    """
    from app.payment_service import refund_booking_amount

    doc, tdb, hotel = await _resolve_booking_by_manage_token(raw_db, raw_token)
    if doc["status"] == "cancelled":
        return await get_manage_booking_payload(raw_db, raw_token)

    payment_doc = await tdb["payments"].find_one(
        {"booking_id": str(doc["_id"]), "status": "paid"}, sort=[("created_at", -1)]
    )
    quote = await compute_refund_quote(tdb, doc, payment_doc)
    if not quote["can_cancel"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=quote["cannot_cancel_reason"] or "Cannot cancel this booking.",
        )

    now = datetime.now(UTC)
    late = bool(quote["is_late"])
    await tdb["bookings"].update_one(
        {"_id": doc["_id"]},
        {
            "$set": {
                "status": "cancelled",
                "cancelled_at": now,
                "cancel_reason": reason.strip()
                or ("Late cancellation by guest" if late else "Cancelled by guest"),
                "late_cancellation": late,
                "updated_at": now,
            }
        },
    )
    if doc.get("reservation_id"):
        try:
            await tdb["reservations"].update_one(
                {"_id": ObjectId(str(doc["reservation_id"]))},
                {"$set": {"status": "cancelled", "updated_at": now}},
            )
        except InvalidId:
            pass

    await record_audit_event(
        tdb,
        actor_id="visitor",
        actor_role="guest",
        actor_type="user",
        action="booking.cancelled",
        task_id=str(doc["_id"]),
        note=(
            "Cancelled "
            f"{doc['code']}"
            " via manage page (late="
            f"{late}"
            ") for "
            f"{mask_email(doc['guest_email'])}"
        ),
    )

    refund_str: str | None = None
    refund_amt = float(quote["refund_amount"] or 0.0)
    if refund_amt > 0 and payment_doc is not None:
        await record_audit_event(
            tdb,
            actor_id="visitor",
            actor_role="guest",
            actor_type="user",
            action="refund.requested",
            task_id=str(doc["_id"]),
            note=f"Requested {quote['currency']} {refund_amt} refund on guest cancellation",
        )
        ok = await refund_booking_amount(
            tdb,
            doc,
            payment_doc,
            amount=refund_amt,
            reason=reason.strip() or "Guest cancellation via manage link",
            actor_id="visitor",
            actor_role="guest",
        )
        if ok:
            refund_str = f"{quote['currency']} {refund_amt:,.2f}"

    fresh_doc = await tdb["bookings"].find_one({"_id": doc["_id"]}) or doc
    await dispatch_booking_email(
        tdb,
        hotel["id"],
        fresh_doc,
        email_type="cancellation_confirmed",
        payment_doc=payment_doc,
        refund_amount_str=refund_str,
    )
    return await get_manage_booking_payload(raw_db, raw_token)


# ── Manager: Bookings List, Detail, Release, Cancel ─────────────────────────


async def list_manager_bookings(
    tdb: TenantDatabase,
    *,
    status_filter: str | None = None,
    room_type: str | None = None,
    code: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    source: str | None = None,
) -> list[dict[str, Any]]:
    await expire_stale_holds(tdb)
    filt: dict[str, Any] = {}
    if status_filter in ("held", "confirmed", "cancelled", "expired"):
        filt["status"] = status_filter
    if room_type:
        filt["room_type"] = room_type
    if source in ("web", "concierge"):
        if source == "web":
            filt["$or"] = [{"source": "web"}, {"source": {"$exists": False}}]
        else:
            filt["source"] = "concierge"
    if code:
        filt["code"] = {"$regex": code.strip(), "$options": "i"}
    if date_from:
        filt.setdefault("check_in", {})["$gte"] = _date_to_utc_dt(
            _parse_iso_date(date_from, "date_from")
        )
    if date_to:
        filt.setdefault("check_out", {})["$lte"] = _date_to_utc_dt(
            _parse_iso_date(date_to, "date_to")
        )

    docs = await tdb["bookings"].find(filt, sort=[("created_at", -1)]).to_list(length=300)
    return [_serialize_booking(d, mask_contact=True) for d in docs]


async def get_manager_booking_detail(tdb: TenantDatabase, booking_id: str) -> dict[str, Any]:
    await expire_stale_holds(tdb)
    oid = parse_object_id(booking_id, "Booking")
    doc = await tdb["bookings"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    events = (
        await tdb["audit_events"]
        .find({"task_id": booking_id}, sort=[("timestamp", -1)])
        .to_list(length=50)
    )
    audit_trail = [
        {
            "id": str(ev["_id"]),
            "action": ev.get("action", ""),
            "actor_role": ev.get("actor_role", ""),
            "note": ev.get("note", ""),
            "timestamp": _utc_iso(ev.get("timestamp")),
        }
        for ev in events
    ]
    email_docs = (
        await tdb["email_events"]
        .find({"booking_id": booking_id}, sort=[("created_at", -1)])
        .to_list(length=50)
    )
    email_events = [
        {
            "id": str(em["_id"]),
            "type": em.get("type", ""),
            "status": em.get("status", ""),
            "error": em.get("error"),
            "recipient_masked": em.get("recipient_masked", ""),
            "subject": em.get("subject", ""),
            "created_at": _utc_iso(em.get("created_at")),
        }
        for em in email_docs
    ]
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": booking_id}, sort=[("created_at", -1)]
    )
    refund_quote = await compute_refund_quote(tdb, doc, payment_doc)
    return {
        "booking": _serialize_booking(doc, mask_contact=True),
        "audit": audit_trail,
        "email_events": email_events,
        "refund_quote": refund_quote,
    }


async def manager_release_hold(
    tdb: TenantDatabase, booking_id: str, *, reason: str, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(booking_id, "Booking")
    doc = await tdb["bookings"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if doc["status"] != "held":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only held bookings can be released (current status: {doc['status']}).",
        )
    now = datetime.now(UTC)
    await tdb["bookings"].update_one(
        {"_id": oid, "status": "held"},
        {
            "$set": {
                "status": "cancelled",
                "cancelled_at": now,
                "cancel_reason": reason.strip(),
                "updated_at": now,
            }
        },
    )
    await record_audit_event(
        tdb,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="booking.released",
        task_id=booking_id,
        note=f"Released hold {doc['code']} ({mask_email(doc['guest_email'])}): {reason.strip()}",
    )
    return await get_manager_booking_detail(tdb, booking_id)


async def manager_resend_booking_confirmation(
    tdb: TenantDatabase, booking_id: str, *, actor_id: str
) -> dict[str, Any]:
    """Resend booking confirmation email from the manager portal."""
    oid = parse_object_id(booking_id, "Booking")
    doc = await tdb["bookings"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if doc.get("status") != "confirmed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only confirmed bookings can have confirmation emails resent.",
        )
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": booking_id, "status": "paid"}, sort=[("created_at", -1)]
    )
    await dispatch_booking_email(
        tdb,
        tdb.hotel_id,
        doc,
        email_type="booking_confirmed",
        payment_doc=payment_doc,
        include_ics=True,
    )
    await record_audit_event(
        tdb,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="email.resent",
        task_id=booking_id,
        note=f"Resent confirmation email for {doc['code']} ({mask_email(doc['guest_email'])})",
    )
    return await get_manager_booking_detail(tdb, booking_id)


async def manager_regenerate_booking_links(
    tdb: TenantDatabase, booking_id: str, *, actor_id: str
) -> dict[str, Any]:
    "Rotate manage token and stay_nonce, invalidating all previous /b/:token and /s/:token links."
    oid = parse_object_id(booking_id, "Booking")
    doc = await tdb["bookings"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")

    now = datetime.now(UTC)
    new_manage = secrets.token_urlsafe(32)
    await tdb["bookings"].update_one(
        {"_id": oid},
        {
            "$set": {
                "manage_token_hash": hash_invite_token(new_manage),
                "manage_token_enc": seal_token(new_manage),
                "updated_at": now,
            }
        },
    )
    if doc.get("reservation_id"):
        try:
            await tdb["reservations"].update_one(
                {"_id": ObjectId(str(doc["reservation_id"]))},
                {"$set": {"stay_nonce": secrets.token_hex(6), "updated_at": now}},
            )
        except InvalidId:
            pass

    await record_audit_event(
        tdb,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="booking.links_regenerated",
        task_id=booking_id,
        note=f"Regenerated manage and stay links for {doc['code']} (previous links revoked)",
    )
    return await get_manager_booking_detail(tdb, booking_id)


async def manager_cancel_booking(
    tdb: TenantDatabase,
    booking_id: str,
    *,
    reason: str,
    actor_id: str,
    refund_choice: str = "policy",
) -> dict[str, Any]:
    from app.payment_service import refund_booking_amount

    oid = parse_object_id(booking_id, "Booking")
    doc = await tdb["bookings"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if doc["status"] not in ("held", "confirmed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel booking in status '{doc['status']}'.",
        )
    now = datetime.now(UTC)
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": booking_id, "status": "paid"}, sort=[("created_at", -1)]
    )
    quote = await compute_refund_quote(tdb, doc, payment_doc)
    await tdb["bookings"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": "cancelled",
                "cancelled_at": now,
                "cancel_reason": reason.strip(),
                "late_cancellation": bool(quote["is_late"]),
                "updated_at": now,
            }
        },
    )
    if doc.get("reservation_id"):
        try:
            await tdb["reservations"].update_one(
                {"_id": ObjectId(str(doc["reservation_id"]))},
                {"$set": {"status": "cancelled", "updated_at": now}},
            )
        except InvalidId:
            pass

    await record_audit_event(
        tdb,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="booking.cancelled",
        task_id=booking_id,
        note=(
            "Cancelled booking "
            f"{doc['code']}"
            " (refund_choice="
            f"{refund_choice}"
            ", "
            f"{mask_email(doc['guest_email'])}"
            "): "
            f"{reason.strip()}"
        ),
    )

    refund_str: str | None = None
    refund_amt = 0.0
    if payment_doc is not None and refund_choice != "none":
        if refund_choice == "full":
            refund_amt = float(quote["paid_amount"] or 0.0)
        else:
            refund_amt = float(quote["refund_amount"] or 0.0)
        if refund_amt > 0:
            await record_audit_event(
                tdb,
                actor_id=actor_id,
                actor_role="manager",
                actor_type="user",
                action="refund.requested",
                task_id=booking_id,
                note=f"Manager requested {quote['currency']} {refund_amt} refund ({refund_choice})",
            )
            ok = await refund_booking_amount(
                tdb,
                doc,
                payment_doc,
                amount=refund_amt,
                reason=reason.strip(),
                actor_id=actor_id,
                actor_role="manager",
            )
            if ok:
                refund_str = f"{quote['currency']} {refund_amt:,.2f}"

    fresh_doc = await tdb["bookings"].find_one({"_id": oid}) or doc
    await dispatch_booking_email(
        tdb,
        tdb.hotel_id,
        fresh_doc,
        email_type="cancellation_confirmed",
        payment_doc=payment_doc,
        refund_amount_str=refund_str,
    )
    return await get_manager_booking_detail(tdb, booking_id)
