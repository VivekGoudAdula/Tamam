"""V2 Outbound Callback engine: guards, consent, Bolna POST /call, DNC list, and live UI state."""

from datetime import UTC, datetime, timedelta
import hashlib
import re
import secrets
from typing import Any

from fastapi import HTTPException, status

from app.bolna_client import BolnaClientError, get_account, place_call
from app.config import get_settings
from app.platform import resolve_hotel_modules
from app.public_service import check_rate_limit
from app.safety import mask_phone
from app.security import seal_token
from app.task_service import parse_object_id, record_audit_event
from app.tenant import TenantDatabase

CALLBACK_DISCLOSURE_TEXT = (
    "An AI assistant will call this number. The call may be transcribed. You can say stop at any time."
)
CALLBACK_CONSENT_VERSION = "v2_2026_12"

E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
PREMIUM_PREFIXES = ("+1900", "+1976", "+4490", "+44871", "+44844", "+971900", "+91900")

DIAL_CODE_TO_COUNTRY = [
    ("+971", "AE"),
    ("+966", "SA"),
    ("+974", "QA"),
    ("+965", "KW"),
    ("+973", "BH"),
    ("+968", "OM"),
    ("+91", "IN"),
    ("+44", "GB"),
    ("+65", "SG"),
    ("+61", "AU"),
    ("+49", "DE"),
    ("+33", "FR"),
    ("+7", "RU"),
    ("+1", "US"),
]


def _hash_value(val: str) -> str:
    """Return SHA-256 hex digest."""
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _infer_country_from_e164(phone: str) -> str | None:
    """Map an E.164 phone prefix to its ISO country code."""
    for prefix, code in DIAL_CODE_TO_COUNTRY:
        if phone.startswith(prefix):
            return code
    return None


def validate_callback_phone(
    phone: str,
    hotel_doc: dict[str, Any],
    voice_settings: dict[str, Any],
) -> str:
    """Validate E.164 format, block premium-rate numbers, and enforce country allowlist."""
    cleaned = re.sub(r"[\s()-]", "", phone.strip())
    if not E164_RE.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please enter a valid phone number in international format (e.g. +971501234567).",
        )
    if any(cleaned.startswith(p) for p in PREMIUM_PREFIXES):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Premium-rate phone numbers are not supported.",
        )

    allowed = {
        str(c).strip().upper()
        for c in (voice_settings.get("allowed_countries") or ["AE", "IN", "US", "GB"])
        if str(c).strip()
    }
    hotel_country = str(hotel_doc.get("country_code") or "").strip().upper()
    if hotel_country:
        allowed.add(hotel_country)
    inferred = _infer_country_from_e164(cleaned)
    if inferred and allowed and inferred not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Outbound calls to {inferred} numbers are not enabled for this hotel.",
        )
    return cleaned


async def is_on_do_not_call(db: TenantDatabase, phone_e164: str) -> bool:
    """Return True if phone_e164 is on the hotel's do-not-call list."""
    p_hash = _hash_value(phone_e164)
    doc = await db["do_not_call"].find_one({"phone_hash": p_hash})
    return doc is not None


async def add_to_do_not_call(
    db: TenantDatabase,
    *,
    phone_hash: str,
    phone_masked: str,
    reason: str,
    call_id: str,
) -> None:
    """Add a phone hash to the hotel's do-not-call list idempotently."""
    now = datetime.now(UTC)
    await db["do_not_call"].update_one(
        {"phone_hash": phone_hash},
        {
            "$setOnInsert": {
                "phone_hash": phone_hash,
                "phone_masked": phone_masked,
                "reason": reason[:200],
                "call_id": call_id,
                "created_at": now,
            }
        },
        upsert=True,
    )
    await record_audit_event(
        db,
        actor_id="voice-agent",
        actor_role="system",
        actor_type="system",
        action="voice.do_not_call_added",
        task_id=call_id,
        note=reason,
    )


async def create_and_place_callback(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    *,
    phone: str,
    language: str,
    topic: str,
    first_name: str,
    consent: bool,
    client_ip: str,
    session_id: str | None = None,
    guest_id: str | None = None,
    reservation_id: str | None = None,
    honeypot: str = "",
) -> dict[str, Any]:
    """Validate all guards, store callback_request + consent, and place one Bolna POST /call."""
    if honeypot.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid request.")
    if not consent:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please confirm call consent before requesting a phone call.",
        )

    mods = resolve_hotel_modules(hotel_doc)
    cfg = get_settings()
    if not mods["voice"] or not cfg.voice_enabled or not cfg.bolna_api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Phone callbacks are currently unavailable. Please use chat instead.",
        )

    from app.voice_service import _is_within_business_hours, get_monthly_voice_minutes, get_voice_settings

    vs = await get_voice_settings(db)
    clean_phone = validate_callback_phone(phone, hotel_doc, vs)

    # Guard: hotel allowed hours
    if not _is_within_business_hours(vs, hotel_doc.get("timezone")):
        start_h = vs.get("business_hours_start", "08:00")
        end_h = vs.get("business_hours_end", "21:00")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Phone callbacks are available between {start_h} and {end_h} hotel time. Please use chat now or try then.",
        )

    # Guard: do-not-call list
    if await is_on_do_not_call(db, clean_phone):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This number is on the do-not-call list. Please use chat instead.",
        )

    # Guard: rate limits & monthly cap (count non-failed calls per number so config errors don't lock out)
    p_hash = _hash_value(clean_phone)
    one_hour_ago = datetime.now(UTC) - timedelta(hours=1)
    one_day_ago = datetime.now(UTC) - timedelta(days=1)
    recent_hr = await db["callback_requests"].count_documents(
        {
            "phone_hash": p_hash,
            "status": {"$in": ["queued", "calling", "in_call", "completed", "no_answer"]},
            "created_at": {"$gte": one_hour_ago},
        }
    )
    if recent_hr >= 1:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="A callback was already placed to this number recently. Please wait an hour or use chat.",
        )
    recent_day = await db["callback_requests"].count_documents(
        {
            "phone_hash": p_hash,
            "status": {"$in": ["queued", "calling", "in_call", "completed", "no_answer"]},
            "created_at": {"$gte": one_day_ago},
        }
    )
    if recent_day >= 3:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily callback limit reached for this number. Please use chat.",
        )
    check_rate_limit(f"cb_ip:{db.hotel_id}:{client_ip}", limit=10, window_seconds=3600)
    check_rate_limit(f"cb_hotel:{db.hotel_id}", limit=30, window_seconds=3600)

    used_min = await get_monthly_voice_minutes(db)
    if used_min >= int(vs.get("monthly_minutes_cap") or 500):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="This hotel has reached its monthly phone minutes limit. Please use chat.",
        )

    # Guard: language-specific agent ID
    lang_key = "hi" if language == "hi" else "en"
    agent_id = (
        vs.get("bolna_agent_id_hi") if lang_key == "hi" else vs.get("bolna_agent_id_en")
    ) or vs.get("bolna_agent_id") or cfg.bolna_agent_id.strip()
    if not agent_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Voice agent for {lang_key.upper()} is not configured yet. Please use chat.",
        )

    # Guard: Bolna wallet balance above minimum
    acct = await get_account()
    min_wallet = float(vs.get("min_wallet_balance") or 1.0)
    if not acct.get("connected") or (acct.get("wallet") is not None and float(acct["wallet"]) < min_wallet):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Phone service balance is currently low. Please use chat instead.",
        )

    now = datetime.now(UTC)
    raw_cb_token = secrets.token_urlsafe(24)
    cb_token_hash = _hash_value(raw_cb_token)
    masked = mask_phone(clean_phone)

    cb_doc: dict[str, Any] = {
        "session_id": session_id,
        "guest_id": guest_id,
        "reservation_id": reservation_id,
        "phone_sealed": seal_token(clean_phone),
        "phone_masked": masked,
        "phone_hash": p_hash,
        "language": lang_key,
        "topic": topic.strip() or "general",
        "first_name": first_name.strip() or "Guest",
        "status": "queued",
        "bolna_execution_id": None,
        "callback_token_hash": cb_token_hash,
        "consent": {
            "accepted": True,
            "at": now.isoformat(),
            "ip": client_ip,
            "text_version": CALLBACK_CONSENT_VERSION,
            "text": CALLBACK_DISCLOSURE_TEXT,
        },
        "cards": [],
        "tasks_created": [],
        "summary": "",
        "error_reason": None,
        "created_at": now,
        "updated_at": now,
        "completed_at": None,
    }
    res = await db["callback_requests"].insert_one(cb_doc)
    cb_id = str(res.inserted_id)

    try:
        call_res = await place_call(
            agent_id=agent_id,
            recipient_phone_number=clean_phone,
            from_phone_number=vs.get("dialed_number") or None,
            user_data={
                "first_name": cb_doc["first_name"],
                "hotel_name": str(hotel_doc.get("name") or "the hotel"),
                "topic": cb_doc["topic"],
                "language": lang_key,
                "callback_token": raw_cb_token,
            },
        )
    except BolnaClientError as exc:
        await db["callback_requests"].update_one(
            {"_id": res.inserted_id},
            {"$set": {"status": "failed", "error_reason": str(exc), "updated_at": datetime.now(UTC)}},
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not connect the phone call right now. Please try chat instead.",
        ) from exc

    exec_id = str(call_res.get("execution_id") or "")
    await db["callback_requests"].update_one(
        {"_id": res.inserted_id},
        {"$set": {"status": "calling", "bolna_execution_id": exec_id, "updated_at": datetime.now(UTC)}},
    )
    if exec_id:
        await db["voice_calls"].insert_one(
            {
                "call_id": exec_id,
                "callback_request_id": cb_id,
                "caller_masked": masked,
                "caller_hash": p_hash,
                "verified": bool(reservation_id),
                "verification_method": "callback_session" if reservation_id else "callback_public",
                "reservation_id": reservation_id,
                "guest_first_name": cb_doc["first_name"],
                "language": lang_key,
                "topic": cb_doc["topic"],
                "name_confirmed": False,
                "turns": 0,
                "transcript": [],
                "status": "queued",
                "outcome": "active",
                "tasks_created": [],
                "errors": [],
                "duration_seconds": 0,
                "bolna_credits": 0.0,
                "webhook_events": [],
                "started_at": now,
                "ended_at": None,
                "updated_at": now,
            }
        )

    await record_audit_event(
        db,
        actor_id=guest_id or session_id or "visitor",
        actor_role="guest",
        actor_type="user",
        action="voice.callback_requested",
        task_id=cb_id,
        note=f"Placed outbound callback ({lang_key}, {masked})",
    )
    fresh = await db["callback_requests"].find_one({"_id": res.inserted_id}) or cb_doc
    return serialize_callback_request(fresh)


def serialize_callback_request(doc: dict[str, Any]) -> dict[str, Any]:
    """Return guest-safe callback request payload (never returns raw phone or token)."""
    return {
        "id": str(doc["_id"]),
        "status": doc.get("status", "queued"),
        "phone_masked": doc.get("phone_masked", ""),
        "language": doc.get("language", "en"),
        "topic": doc.get("topic", ""),
        "cards": doc.get("cards", []),
        "tasks_created": doc.get("tasks_created", []),
        "summary": doc.get("summary", ""),
        "error_reason": doc.get("error_reason"),
        "created_at": doc["created_at"].isoformat() if isinstance(doc.get("created_at"), datetime) else None,
        "completed_at": doc["completed_at"].isoformat() if isinstance(doc.get("completed_at"), datetime) else None,
    }


async def get_callback_status(db: TenantDatabase, callback_id: str) -> dict[str, Any]:
    """Fetch current callback request status and live cards."""
    oid = parse_object_id(callback_id, "CallbackRequest")
    doc = await db["callback_requests"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Callback request not found")
    return serialize_callback_request(doc)


async def cancel_callback_request(db: TenantDatabase, callback_id: str, *, actor_id: str) -> dict[str, Any]:
    """Cancel a queued/calling callback request."""
    oid = parse_object_id(callback_id, "CallbackRequest")
    doc = await db["callback_requests"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Callback request not found")
    if doc.get("status") not in {"queued", "calling"}:
        return serialize_callback_request(doc)
    now = datetime.now(UTC)
    await db["callback_requests"].update_one(
        {"_id": oid},
        {"$set": {"status": "cancelled", "completed_at": now, "updated_at": now}},
    )
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="guest",
        actor_type="user",
        action="voice.callback_cancelled",
        task_id=callback_id,
    )
    fresh = await db["callback_requests"].find_one({"_id": oid}) or doc
    return serialize_callback_request(fresh)


async def cleanup_expired_callback_phones(db: TenantDatabase) -> int:
    """Delete encrypted phone numbers 30 days after callback completion."""
    cutoff = datetime.now(UTC) - timedelta(days=30)
    res = await db["callback_requests"].update_many(
        {"completed_at": {"$lte": cutoff}, "phone_sealed": {"$ne": None}},
        {"$set": {"phone_sealed": None, "updated_at": datetime.now(UTC)}},
    )
    return int(res.modified_count)
