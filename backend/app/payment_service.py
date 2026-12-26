"""B3 Payment service: Cashfree Payment Links, webhook reconciliation, and refunds."""

import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings
from app.payment_adapter import CashfreePaymentAdapter, PaymentAdapter
from app.platform import get_hotel_by_id
from app.safety import mask_email
from app.task_service import parse_object_id, record_audit_event
from app.tenant import TenantDatabase, tenant_db

CASHFREE_ACCEPTED_CURRENCIES = frozenset({"INR"})


def _utc_iso(value: Any) -> str | None:
    if not isinstance(value, datetime):
        return None
    dt = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return dt.isoformat()


def _mask_ref(ref: str | None) -> str:
    val = (ref or "").strip()
    if not val:
        return "—"
    if len(val) <= 4:
        return "*" * len(val)
    return f"{'*' * max(4, len(val) - 4)}{val[-4:]}"


def _build_adapter(*, hotel_live_enabled: bool = False) -> PaymentAdapter:
    settings = get_settings()
    return CashfreePaymentAdapter(
        app_id=settings.cashfree_app_id,
        secret_key=settings.cashfree_secret_key,
        env=settings.cashfree_env,
        api_version=settings.cashfree_api_version,
        hotel_live_enabled=hotel_live_enabled,
    )


async def get_payment_settings(tdb: TenantDatabase) -> dict[str, Any]:
    """Return per-hotel payment settings (live mode stays locked)."""
    doc = await tdb["settings"].find_one({"key": "payment_settings"}) or {}
    return {
        "pay_now_enabled": bool(doc.get("pay_now_enabled", True)),
        "charge_rule": str(doc.get("charge_rule") or "full"),
        "charge_percent": float(doc.get("charge_percent") or 100.0),
        "demo_exchange_rate": float(doc.get("demo_exchange_rate") or 23.0),
        "live_payments_enabled": False,
        "environment": "sandbox",
    }


async def update_payment_settings(
    tdb: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    """Save per-hotel payment settings."""
    now = datetime.now(UTC)
    update_doc = {
        "key": "payment_settings",
        "pay_now_enabled": bool(payload["pay_now_enabled"]),
        "charge_rule": str(payload["charge_rule"]),
        "charge_percent": float(payload["charge_percent"]),
        "demo_exchange_rate": float(payload["demo_exchange_rate"]),
        "live_payments_enabled": False,
        "updated_at": now,
    }
    await tdb["settings"].update_one({"key": "payment_settings"}, {"$set": update_doc}, upsert=True)
    await record_audit_event(
        tdb,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="payment_settings.updated",
        task_id=tdb.hotel_id,
        note=(f"pay_now={update_doc['pay_now_enabled']}, rule={update_doc['charge_rule']}"),
    )
    return await get_payment_settings(tdb)


def _compute_charge_amount(
    price_snapshot: dict[str, Any],
    payment_settings: dict[str, Any],
) -> dict[str, Any]:
    """Compute server-side charge amount from frozen booking snapshot + charge rule."""
    total = float(price_snapshot.get("total") or 0.0)
    nights = max(1, int(price_snapshot.get("nights") or 1))
    display_currency = str(price_snapshot.get("currency") or "AED").upper()
    rule = payment_settings["charge_rule"]

    if rule == "first_night":
        base_amount = round(total / nights, 2)
    elif rule == "percentage":
        pct = float(payment_settings.get("charge_percent") or 100.0)
        base_amount = round(total * (pct / 100.0), 2)
    else:
        base_amount = round(total, 2)

    base_amount = max(1.0, base_amount)
    rate = float(payment_settings.get("demo_exchange_rate") or 23.0)
    if display_currency in CASHFREE_ACCEPTED_CURRENCIES:
        charge_currency = display_currency
        charge_amount = base_amount
        converted = False
    else:
        charge_currency = "INR"
        charge_amount = round(base_amount * rate, 2)
        converted = True

    return {
        "amount": charge_amount,
        "currency": charge_currency,
        "display_amount": base_amount,
        "display_currency": display_currency,
        "converted_to_inr": converted,
        "demo_exchange_rate": rate if converted else 1.0,
    }


def serialize_payment(doc: dict[str, Any], *, mask_provider_ref: bool = True) -> dict[str, Any]:
    """Serialize a payment record safely (never exposes secrets)."""
    ref = str(doc.get("provider_ref") or doc.get("order_id") or "")
    return {
        "id": str(doc["_id"]),
        "booking_id": str(doc.get("booking_id") or ""),
        "booking_code": str(doc.get("booking_code") or ""),
        "provider": str(doc.get("provider") or "cashfree"),
        "link_id": str(doc.get("link_id") or ""),
        "link_url": str(doc.get("link_url") or ""),
        "provider_ref": _mask_ref(ref) if mask_provider_ref else ref,
        "amount": float(doc.get("amount") or 0.0),
        "currency": str(doc.get("currency") or "INR"),
        "display_amount": float(doc.get("display_amount") or doc.get("amount") or 0.0),
        "display_currency": str(doc.get("display_currency") or doc.get("currency") or "INR"),
        "converted_to_inr": bool(doc.get("converted_to_inr", False)),
        "demo_exchange_rate": float(doc.get("demo_exchange_rate") or 1.0),
        "refunded_amount": float(doc.get("refunded_amount") or 0.0),
        "status": str(doc.get("status") or "created"),
        "paid_at": _utc_iso(doc.get("paid_at")),
        "refunded_at": _utc_iso(doc.get("refunded_at")),
        "created_at": _utc_iso(doc.get("created_at")),
    }


async def _confirm_booking_from_payment(
    tdb: TenantDatabase,
    booking_doc: dict[str, Any],
    payment_doc: dict[str, Any],
    *,
    adapter: PaymentAdapter,
    order_id: str | None,
) -> None:
    """Confirm held booking on verified payment, or handle late payment safely."""
    from app.booking_service import _find_free_rooms_by_type

    now = datetime.now(UTC)
    if booking_doc["status"] == "confirmed":
        if booking_doc.get("payment_status") != "paid":
            await tdb["bookings"].update_one(
                {"_id": booking_doc["_id"]},
                {"$set": {"payment_status": "paid", "payment_method": "online", "updated_at": now}},
            )
        return

    # Check if the room is still free when held or expired (late payment).
    can_confirm = booking_doc["status"] == "held"
    if booking_doc["status"] == "expired":
        free_by_type = await _find_free_rooms_by_type(
            tdb, booking_doc["check_in"], booking_doc["check_out"]
        )
        free_rooms = free_by_type.get(booking_doc["room_type"], [])
        can_confirm = booking_doc["room_number"] in free_rooms

    if can_confirm:
        reservation_doc = {
            "booking_code": booking_doc["code"],
            "stay_nonce": secrets.token_hex(6),
            "guest_name": booking_doc["guest_name"],
            "guest_email": booking_doc["guest_email"],
            "reply_language": booking_doc.get("guest_language", "en"),
            "special_requests": booking_doc.get("special_requests", ""),
            "arrival_time": booking_doc.get("arrival_time"),
            "room_number": booking_doc["room_number"],
            "check_in": booking_doc["check_in"],
            "check_out": booking_doc["check_out"],
            "status": "upcoming",
            "source": "public_booking",
            "created_at": now,
        }
        res_insert = await tdb["reservations"].insert_one(reservation_doc)
        await tdb["bookings"].update_one(
            {"_id": booking_doc["_id"]},
            {
                "$set": {
                    "status": "confirmed",
                    "payment_status": "paid",
                    "payment_method": "online",
                    "reservation_id": str(res_insert.inserted_id),
                    "confirmed_at": now,
                    "updated_at": now,
                }
            },
        )
        await record_audit_event(
            tdb,
            actor_id="cashfree",
            actor_role="system",
            actor_type="system",
            action="booking.confirmed",
            task_id=str(booking_doc["_id"]),
            note=(
                f"Confirmed paid booking {booking_doc['code']} (room {booking_doc['room_number']})"
            ),
        )
        from app.booking_service import dispatch_booking_email

        fresh_booking = await tdb["bookings"].find_one({"_id": booking_doc["_id"]}) or booking_doc
        await dispatch_booking_email(
            tdb,
            tdb.hotel_id,
            fresh_booking,
            email_type="booking_confirmed",
            payment_doc=payment_doc,
            include_ics=True,
        )
        return

    # Late payment and room is no longer available -> auto-refund and alert manager.
    refund_id = f"rf_{secrets.token_hex(10)}"
    if not order_id:
        await _mark_refund_pending_with_alert(
            tdb,
            booking_doc,
            payment_doc,
            reason="Late payment after hold expiry; missing Cashfree order_id",
        )
        return
    try:
        await adapter.refund(
            order_id=order_id,
            amount=float(payment_doc["amount"]),
            refund_id=refund_id,
            note=f"Auto-refund: hold expired and room unavailable for {booking_doc['code']}",
        )
        await tdb["payments"].update_one(
            {"_id": payment_doc["_id"]},
            {
                "$set": {
                    "status": "refunded",
                    "refunded_amount": float(payment_doc["amount"]),
                    "refund_id": refund_id,
                    "refunded_at": now,
                    "updated_at": now,
                }
            },
        )
        await tdb["bookings"].update_one(
            {"_id": booking_doc["_id"]},
            {"$set": {"payment_status": "refunded", "updated_at": now}},
        )
        await record_audit_event(
            tdb,
            actor_id="cashfree",
            actor_role="system",
            actor_type="system",
            action="payment.refunded",
            task_id=str(booking_doc["_id"]),
            note=f"Auto-refunded late payment {payment_doc['link_id']} ({booking_doc['code']})",
        )
    except Exception:
        await _mark_refund_pending_with_alert(
            tdb,
            booking_doc,
            payment_doc,
            reason="Late payment auto-refund failed; manual review required",
        )


async def _mark_refund_pending_with_alert(
    tdb: TenantDatabase,
    booking_doc: dict[str, Any],
    payment_doc: dict[str, Any],
    *,
    reason: str,
) -> None:
    now = datetime.now(UTC)
    await tdb["payments"].update_one(
        {"_id": payment_doc["_id"]},
        {"$set": {"status": "refund_pending", "updated_at": now}},
    )
    await tdb["bookings"].update_one(
        {"_id": booking_doc["_id"]},
        {"$set": {"payment_status": "refund_pending", "updated_at": now}},
    )
    await tdb["alerts"].insert_one(
        {
            "type": "payment_refund_pending",
            "room": booking_doc.get("room_number") or "—",
            "guest_id": "",
            "guest_name": booking_doc.get("guest_name") or "Guest",
            "summary": f"Booking {booking_doc['code']}: {reason}",
            "task_id": str(booking_doc["_id"]),
            "acknowledged": False,
            "acknowledged_by": None,
            "acknowledged_at": None,
            "created_at": now,
        }
    )


async def create_booking_payment_link(
    raw_db: AsyncDatabase, raw_token: str, *, origin_base: str | None = None
) -> dict[str, Any]:
    """Create (or return existing) Cashfree Payment Link for an active held booking."""
    from app.booking_service import _resolve_booking_by_token

    booking_doc, tdb, _hotel = await _resolve_booking_by_token(raw_db, raw_token)
    if booking_doc["status"] == "confirmed" or booking_doc.get("payment_status") == "paid":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This booking is already confirmed.",
        )
    if booking_doc["status"] == "expired":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your hold has expired. Please search again.",
        )
    if booking_doc["status"] != "held":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot start payment in status '{booking_doc['status']}'.",
        )

    pay_settings = await get_payment_settings(tdb)
    if not pay_settings["pay_now_enabled"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Online payment is currently disabled for this property.",
        )

    existing = await tdb["payments"].find_one(
        {"booking_id": str(booking_doc["_id"]), "status": {"$in": ["created", "pending"]}},
        sort=[("created_at", -1)],
    )
    if existing and existing.get("link_url"):
        return serialize_payment(existing, mask_provider_ref=True)

    now = datetime.now(UTC)
    hold_expires = booking_doc["hold_expires_at"]
    if isinstance(hold_expires, datetime) and hold_expires.tzinfo is None:
        hold_expires = hold_expires.replace(tzinfo=UTC)

    # Extend the hold once by 10 minutes when payment starts.
    if not booking_doc.get("payment_extended"):
        hold_expires = max(hold_expires, now) + timedelta(minutes=10)
        await tdb["bookings"].update_one(
            {"_id": booking_doc["_id"], "payment_extended": {"$ne": True}},
            {
                "$set": {
                    "hold_expires_at": hold_expires,
                    "payment_extended": True,
                    "updated_at": now,
                }
            },
        )

    pricing = _compute_charge_amount(booking_doc.get("price_snapshot") or {}, pay_settings)
    link_id = f"tmm_{secrets.token_hex(12)}"
    app_settings = get_settings()
    base_url = app_settings.app_base_url.strip().rstrip("/")
    return_base = base_url
    if (
        not return_base or "localhost" in return_base or "127.0.0.1" in return_base
    ) and origin_base:
        clean_origin = origin_base.strip().rstrip("/")
        if (
            clean_origin.startswith(("https://", "http://"))
            and "localhost" not in clean_origin
            and "127.0.0.1" not in clean_origin
        ):
            return_base = clean_origin
    return_url = f"{return_base}/bookings/{raw_token}?payment_return=1"
    notify_url = f"{base_url}/webhooks/cashfree"

    adapter = _build_adapter(hotel_live_enabled=pay_settings["live_payments_enabled"])
    cf_res = await adapter.create_link(
        link_id=link_id,
        amount=pricing["amount"],
        currency=pricing["currency"],
        purpose=f"Hotel stay {booking_doc['code']}",
        customer_name=booking_doc["guest_name"],
        customer_email=booking_doc["guest_email"],
        customer_phone=booking_doc["guest_phone"],
        return_url=return_url,
        notify_url=notify_url,
        expiry_time=hold_expires,
    )

    payment_doc = {
        "booking_id": str(booking_doc["_id"]),
        "booking_code": booking_doc["code"],
        "provider": "cashfree",
        "link_id": cf_res["link_id"],
        "link_url": cf_res["link_url"],
        "provider_ref": cf_res.get("provider_ref") or "",
        "order_id": None,
        "amount": pricing["amount"],
        "currency": pricing["currency"],
        "display_amount": pricing["display_amount"],
        "display_currency": pricing["display_currency"],
        "converted_to_inr": pricing["converted_to_inr"],
        "demo_exchange_rate": pricing["demo_exchange_rate"],
        "refunded_amount": 0.0,
        "status": "pending",
        "events": [],
        "created_at": now,
        "updated_at": now,
    }
    res = await tdb["payments"].insert_one(payment_doc)
    payment_doc["_id"] = res.inserted_id

    await record_audit_event(
        tdb,
        actor_id="visitor",
        actor_role="guest",
        actor_type="user",
        action="payment.link_created",
        task_id=str(booking_doc["_id"]),
        note=(
            "Created Cashfree link "
            f"{link_id}"
            " for "
            f"{pricing['currency']}"
            " "
            f"{pricing['amount']}"
            " ("
            f"{mask_email(booking_doc['guest_email'])}"
            ")"
        ),
    )
    return serialize_payment(payment_doc, mask_provider_ref=True)


async def create_extension_payment_link(
    tdb: TenantDatabase,
    hotel_doc: dict[str, Any],
    ext_doc: dict[str, Any],
    *,
    assigned_room: str,
    expires_at: datetime,
) -> dict[str, Any]:
    """Create a Cashfree payment link for an approved stay extension."""
    pay_settings = await get_payment_settings(tdb)
    price_snap = dict(ext_doc.get("price_snapshot") or {})
    pricing = _compute_charge_amount(price_snap, {**pay_settings, "charge_rule": "full_amount"})
    now = datetime.now(UTC)
    link_id = f"ext_{secrets.token_hex(12)}"
    app_settings = get_settings()
    base_url = app_settings.app_base_url.rstrip("/")
    return_url = f"{base_url}/guest?extension_paid=1"
    notify_url = f"{base_url}/webhooks/cashfree"

    adapter = _build_adapter(hotel_live_enabled=pay_settings["live_payments_enabled"])
    cf_res = await adapter.create_link(
        link_id=link_id,
        amount=pricing["amount"],
        currency=pricing["currency"],
        purpose=f"Stay extension {ext_doc.get('booking_code') or assigned_room}",
        customer_name=str(ext_doc.get("guest_name") or "Guest"),
        customer_email=str(ext_doc.get("guest_email") or "guest@example.com"),
        customer_phone=str(ext_doc.get("guest_phone") or "9999999999"),
        return_url=return_url,
        notify_url=notify_url,
        expiry_time=expires_at,
    )

    payment_doc = {
        "kind": "extension",
        "extension_id": str(ext_doc["_id"]),
        "booking_id": ext_doc.get("booking_id") or "",
        "booking_code": ext_doc.get("booking_code") or "",
        "provider": "cashfree",
        "link_id": cf_res["link_id"],
        "link_url": cf_res["link_url"],
        "provider_ref": cf_res.get("provider_ref") or "",
        "order_id": None,
        "amount": pricing["amount"],
        "currency": pricing["currency"],
        "display_amount": pricing["display_amount"],
        "display_currency": pricing["display_currency"],
        "converted_to_inr": pricing["converted_to_inr"],
        "demo_exchange_rate": pricing["demo_exchange_rate"],
        "refunded_amount": 0.0,
        "status": "pending",
        "events": [],
        "created_at": now,
        "updated_at": now,
    }
    res = await tdb["payments"].insert_one(payment_doc)
    payment_doc["_id"] = res.inserted_id
    await record_audit_event(
        tdb,
        actor_id="system",
        actor_role="system",
        actor_type="system",
        action="payment.link_created",
        task_id=str(ext_doc["_id"]),
        note=(
            "Created extension payment link "
            f"{cf_res['link_id']}"
            " ("
            f"{pricing['currency']}"
            " "
            f"{pricing['amount']}"
            ")"
        ),
    )
    return serialize_payment(payment_doc, mask_provider_ref=True)


async def sync_payment_from_provider(
    tdb: TenantDatabase,
    booking_doc: dict[str, Any] | None,
    payment_doc: dict[str, Any],
) -> dict[str, Any]:
    """Poll Cashfree status API and verify amount, currency, and link_id before marking paid."""
    if payment_doc["status"] not in ("created", "pending"):
        return payment_doc

    pay_settings = await get_payment_settings(tdb)
    adapter = _build_adapter(hotel_live_enabled=pay_settings["live_payments_enabled"])
    cf_status = await adapter.get_status(payment_doc["link_id"])
    link_status = cf_status["link_status"]
    now = datetime.now(UTC)

    if link_status == "PAID":
        amount_ok = Decimal(str(cf_status["amount"])) == Decimal(str(payment_doc["amount"]))
        currency_ok = cf_status["currency"].upper() == str(payment_doc["currency"]).upper()
        link_ok = cf_status["link_id"] == payment_doc["link_id"]
        if not (amount_ok and currency_ok and link_ok):
            await tdb["payments"].update_one(
                {"_id": payment_doc["_id"]},
                {"$set": {"status": "failed", "updated_at": now}},
            )
            await record_audit_event(
                tdb,
                actor_id="cashfree",
                actor_role="system",
                actor_type="system",
                action="payment.failed",
                task_id=str(
                    (booking_doc or {}).get("_id")
                    or payment_doc.get("extension_id")
                    or payment_doc["_id"]
                ),
                note=f"Amount/currency/link mismatch on {payment_doc['link_id']}",
            )
            return await tdb["payments"].find_one({"_id": payment_doc["_id"]}) or payment_doc

        order_id = cf_status.get("order_id") or payment_doc.get("order_id")
        claimed = await tdb["payments"].update_one(
            {"_id": payment_doc["_id"], "status": {"$in": ["created", "pending"]}},
            {
                "$set": {
                    "status": "paid",
                    "order_id": order_id,
                    "provider_ref": cf_status.get("provider_ref")
                    or payment_doc.get("provider_ref", ""),
                    "paid_at": now,
                    "updated_at": now,
                }
            },
        )
        if not claimed.modified_count:
            return await tdb["payments"].find_one({"_id": payment_doc["_id"]}) or payment_doc
        await record_audit_event(
            tdb,
            actor_id="cashfree",
            actor_role="system",
            actor_type="system",
            action="payment.paid",
            task_id=str(
                (booking_doc or {}).get("_id")
                or payment_doc.get("extension_id")
                or payment_doc["_id"]
            ),
            note=(
                "Verified payment "
                f"{payment_doc['link_id']}"
                " ("
                f"{payment_doc['currency']}"
                " "
                f"{payment_doc['amount']}"
                ")"
            ),
        )
        fresh_payment = await tdb["payments"].find_one({"_id": payment_doc["_id"]}) or payment_doc
        if payment_doc.get("kind") == "extension":
            from app.stay_modification_service import confirm_extension_from_payment

            hotel_doc = await get_hotel_by_id(tdb["payments"]._col.database, tdb.hotel_id) or {}
            await confirm_extension_from_payment(tdb, hotel_doc, fresh_payment)
        elif booking_doc is not None:
            await _confirm_booking_from_payment(
                tdb, booking_doc, fresh_payment, adapter=adapter, order_id=order_id
            )
        return await tdb["payments"].find_one({"_id": payment_doc["_id"]}) or fresh_payment

    if link_status in ("EXPIRED", "CANCELLED"):
        mapped = "expired" if link_status == "EXPIRED" else "failed"
        await tdb["payments"].update_one(
            {"_id": payment_doc["_id"]},
            {"$set": {"status": mapped, "updated_at": now}},
        )
        await record_audit_event(
            tdb,
            actor_id="cashfree",
            actor_role="system",
            actor_type="system",
            action=f"payment.{mapped}",
            task_id=str(
                (booking_doc or {}).get("_id")
                or payment_doc.get("extension_id")
                or payment_doc["_id"]
            ),
            note=f"Cashfree link {payment_doc['link_id']} status {link_status}",
        )
        return await tdb["payments"].find_one({"_id": payment_doc["_id"]}) or payment_doc

    return payment_doc


async def handle_cashfree_webhook(
    raw_db: AsyncDatabase, raw_body: bytes, headers: dict[str, str], payload: dict[str, Any]
) -> dict[str, str]:
    """Verify Cashfree webhook signature, resolve hotel from stored link_id, and reconcile."""
    adapter = _build_adapter(hotel_live_enabled=False)
    if not adapter.verify_webhook(raw_body, headers):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature"
        )

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    link_id = str(data.get("link_id") or "").strip()
    if not link_id:
        return {"status": "ignored"}

    raw_payment = await raw_db["payments"].find_one({"link_id": link_id})
    if raw_payment is None:
        return {"status": "ignored"}

    hotel_id = str(raw_payment.get("hotel_id") or "")
    hotel_doc = await get_hotel_by_id(raw_db, hotel_id)
    if hotel_doc is None:
        return {"status": "ignored"}
    from app.platform import resolve_hotel_modules

    if not resolve_hotel_modules(hotel_doc)["booking"]:
        return {"status": "skipped", "reason": "booking module disabled"}
    tdb = tenant_db(raw_db, hotel_id)

    order_block = data.get("order") if isinstance(data.get("order"), dict) else {}
    event_id = str(
        headers.get("x-webhook-id")
        or (
            f"{payload.get('type', 'EVENT')}"
            ":"
            f"{link_id}"
            ":"
            f"{payload.get('event_time', '')}"
            ":"
            f"{order_block.get('order_id', '')}"
        )
    )
    if event_id in (raw_payment.get("events") or []):
        return {"status": "duplicate"}

    if order_block.get("order_id") and not raw_payment.get("order_id"):
        await tdb["payments"].update_one(
            {"_id": raw_payment["_id"]},
            {"$set": {"order_id": str(order_block["order_id"])}},
        )
        raw_payment["order_id"] = str(order_block["order_id"])

    booking_doc = None
    if raw_payment.get("booking_id"):
        booking_doc = await tdb["bookings"].find_one(
            {"_id": ObjectId(str(raw_payment["booking_id"]))}
        )
    if booking_doc is None and raw_payment.get("kind") != "extension":
        return {"status": "ignored"}

    await sync_payment_from_provider(tdb, booking_doc, raw_payment)
    await tdb["payments"].update_one(
        {"_id": raw_payment["_id"]}, {"$addToSet": {"events": event_id}}
    )
    return {"status": "ok"}


async def get_public_payment_status(raw_db: AsyncDatabase, raw_token: str) -> dict[str, Any]:
    """Poll payment & booking status for /public/bookings/{token}/payment-status."""
    from app.booking_service import _resolve_booking_by_token, get_public_booking_by_token

    booking_doc, tdb, _hotel = await _resolve_booking_by_token(raw_db, raw_token)
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": str(booking_doc["_id"])}, sort=[("created_at", -1)]
    )
    if payment_doc and payment_doc["status"] in ("created", "pending"):
        await sync_payment_from_provider(tdb, booking_doc, payment_doc)
    return await get_public_booking_by_token(raw_db, raw_token)


async def get_booking_payment_context(
    tdb: TenantDatabase, booking_doc: dict[str, Any]
) -> dict[str, Any]:
    """Build safe payment summary + charge preview for public booking responses."""
    pay_settings = await get_payment_settings(tdb)
    preview = _compute_charge_amount(booking_doc.get("price_snapshot") or {}, pay_settings)
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": str(booking_doc["_id"])}, sort=[("created_at", -1)]
    )
    return {
        "payment": serialize_payment(payment_doc, mask_provider_ref=True) if payment_doc else None,
        "payment_settings": pay_settings,
        "charge_preview": preview,
    }


async def refund_booking_amount(
    tdb: TenantDatabase,
    booking_doc: dict[str, Any],
    payment_doc: dict[str, Any],
    *,
    amount: float,
    reason: str,
    actor_id: str,
    actor_role: str,
) -> bool:
    "Refund a specific amount on a paid booking via PaymentAdapter, audit, and send refund email."
    pay_settings = await get_payment_settings(tdb)
    adapter = _build_adapter(hotel_live_enabled=pay_settings["live_payments_enabled"])
    order_id = payment_doc.get("order_id")
    if not order_id:
        cf_status = await adapter.get_status(payment_doc["link_id"])
        order_id = cf_status.get("order_id")
    if not order_id:
        await _mark_refund_pending_with_alert(
            tdb, booking_doc, payment_doc, reason="Refund skipped: missing Cashfree order_id"
        )
        return False

    now = datetime.now(UTC)
    refund_id = f"rf_{secrets.token_hex(10)}"
    already = float(payment_doc.get("refunded_amount") or 0.0)
    remaining = round(max(0.0, float(payment_doc["amount"]) - already), 2)
    refund_amt = round(min(float(amount), remaining), 2)
    if refund_amt <= 0:
        return False
    try:
        await adapter.refund(order_id=order_id, amount=refund_amt, refund_id=refund_id, note=reason)
        await tdb["payments"].update_one(
            {"_id": payment_doc["_id"]},
            {
                "$set": {
                    "status": "refunded",
                    "order_id": order_id,
                    "refund_id": refund_id,
                    "refunded_amount": round(already + refund_amt, 2),
                    "refund_reason": reason.strip(),
                    "refunded_at": now,
                    "updated_at": now,
                }
            },
        )
        await tdb["bookings"].update_one(
            {"_id": booking_doc["_id"]},
            {"$set": {"payment_status": "refunded", "updated_at": now}},
        )
        await record_audit_event(
            tdb,
            actor_id=actor_id,
            actor_role=actor_role,
            actor_type="user",
            action="payment.refunded",
            task_id=str(booking_doc["_id"]),
            note=(
                "Refunded "
                f"{payment_doc['currency']}"
                " "
                f"{refund_amt}"
                " ("
                f"{booking_doc['code']}"
                "): "
                f"{reason.strip()}"
            ),
        )
        from app.booking_service import dispatch_booking_email

        await dispatch_booking_email(
            tdb,
            tdb.hotel_id,
            booking_doc,
            email_type="refund_processed",
            payment_doc=payment_doc,
            refund_amount_str=f"{payment_doc['currency']} {refund_amt:,.2f}",
        )
        return True
    except Exception:
        await _mark_refund_pending_with_alert(
            tdb,
            booking_doc,
            payment_doc,
            reason=f"Refund failed ({reason.strip()}); manual review needed",
        )
        return False


async def refund_booking_payment_auto(
    tdb: TenantDatabase, booking_doc: dict[str, Any], *, reason: str
) -> None:
    """Automatically refund a paid booking cancelled inside the free cancellation window."""
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": str(booking_doc["_id"]), "status": "paid"}, sort=[("created_at", -1)]
    )
    if payment_doc is None:
        return
    remaining = max(
        0.0, float(payment_doc["amount"]) - float(payment_doc.get("refunded_amount") or 0.0)
    )
    await refund_booking_amount(
        tdb,
        booking_doc,
        payment_doc,
        amount=remaining,
        reason=reason,
        actor_id="visitor",
        actor_role="guest",
    )


async def list_manager_payments(tdb: TenantDatabase) -> list[dict[str, Any]]:
    """List tenant-scoped payment records for the manager portal."""
    docs = await tdb["payments"].find({}, sort=[("created_at", -1)]).to_list(length=300)
    return [serialize_payment(d, mask_provider_ref=True) for d in docs]


async def manager_refund_payment(
    tdb: TenantDatabase,
    payment_id: str,
    *,
    reason: str,
    amount: float | None,
    actor_id: str,
) -> dict[str, Any]:
    """Initiate a full or partial refund from the manager portal with required reason."""
    oid = parse_object_id(payment_id, "Payment")
    payment_doc = await tdb["payments"].find_one({"_id": oid})
    if payment_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    if payment_doc["status"] not in ("paid", "refund_pending"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot refund payment in status '{payment_doc['status']}'.",
        )

    total_paid = float(payment_doc["amount"])
    already_refunded = float(payment_doc.get("refunded_amount") or 0.0)
    remaining = round(max(0.0, total_paid - already_refunded), 2)
    refund_amt = round(float(amount), 2) if amount is not None else remaining
    if refund_amt <= 0 or refund_amt > remaining:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Refund amount must be between 0.01 and {remaining}.",
        )

    pay_settings = await get_payment_settings(tdb)
    adapter = _build_adapter(hotel_live_enabled=pay_settings["live_payments_enabled"])
    order_id = payment_doc.get("order_id")
    if not order_id:
        cf_status = await adapter.get_status(payment_doc["link_id"])
        order_id = cf_status.get("order_id")
    if not order_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cashfree order ID not found for this payment link.",
        )

    refund_id = f"rf_{secrets.token_hex(10)}"
    await adapter.refund(
        order_id=order_id,
        amount=refund_amt,
        refund_id=refund_id,
        note=reason.strip(),
    )
    now = datetime.now(UTC)
    new_refunded = round(already_refunded + refund_amt, 2)
    await tdb["payments"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": "refunded",
                "order_id": order_id,
                "refund_id": refund_id,
                "refunded_amount": new_refunded,
                "refund_reason": reason.strip(),
                "refunded_at": now,
                "updated_at": now,
            }
        },
    )
    await tdb["bookings"].update_one(
        {"_id": ObjectId(str(payment_doc["booking_id"]))},
        {"$set": {"payment_status": "refunded", "updated_at": now}},
    )
    await record_audit_event(
        tdb,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="payment.refunded",
        task_id=str(payment_doc["booking_id"]),
        note=(
            "Refunded "
            f"{payment_doc['currency']}"
            " "
            f"{refund_amt}"
            " for "
            f"{payment_doc['booking_code']}"
            ": "
            f"{reason.strip()}"
        ),
    )
    updated = await tdb["payments"].find_one({"_id": oid}) or payment_doc
    return serialize_payment(updated, mask_provider_ref=True)
