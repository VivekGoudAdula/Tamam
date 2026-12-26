"""V1 Bolna Voice Gateway: tenant resolution, caller verification, spoken agent
pipeline, and link outbox.
"""

import asyncio
import hashlib
import hmac
import re
import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from fastapi import HTTPException, status
from pymongo.asynchronous.database import AsyncDatabase

from app.agent import run_guest_agent
from app.concierge_agent import run_public_concierge
from app.config import get_settings
from app.email_service import queue_simple_stay_email
from app.platform import get_hotel_by_id, resolve_hotel_modules
from app.public_service import check_rate_limit
from app.safety import (
    detect_card_number,
    detect_emergency,
    detect_prompt_injection,
    mask_phone,
    redact_pii,
    trigger_emergency_escalation,
)
from app.task_service import create_task_record, parse_object_id, record_audit_event
from app.tenant import TenantDatabase, tenant_db

DEFAULT_VOICE_SETTINGS: dict[str, Any] = {
    "dialed_number": "",
    "dialed_number_norm": "",
    "enabled_languages": ["en"],
    "transfer_number": "",
    "after_hours_message": (
        "Our front desk is currently handling urgent calls. "
        "We have logged your callback request and will reach out shortly."
    ),
    "disclosure_text": "This is Tamam, the AI assistant of {hotel}. This call may be transcribed.",
    "monthly_minutes_cap": 500,
    "business_hours_start": "00:00",
    "business_hours_end": "23:59",
}


def _norm_phone(raw: str | None) -> str:
    """Normalize a phone number to digits only for matching."""
    return re.sub(r"\D", "", str(raw or ""))


def _hash_phone(norm_digits: str) -> str:
    """Hash normalized phone digits with SHA-256."""
    return hashlib.sha256(norm_digits.encode("utf-8")).hexdigest()


def _format_spoken_dates(text: str) -> str:
    """Convert ISO dates and short weekday/month abbreviations into natural spoken dates."""

    def _repl(match: re.Match[str]) -> str:
        try:
            d = date.fromisoformat(match.group(0))
            return d.strftime("%A %d %B").replace(" 0", " ")
        except ValueError:
            return match.group(0)

    out = re.sub(r"\b20\d{2}-\d{2}-\d{2}\b", _repl, text)
    replacements = {
        "Mon": "Monday",
        "Tue": "Tuesday",
        "Wed": "Wednesday",
        "Thu": "Thursday",
        "Fri": "Friday",
        "Sat": "Saturday",
        "Sun": "Sunday",
        "Jan": "January",
        "Feb": "February",
        "Mar": "March",
        "Apr": "April",
        "Jun": "June",
        "Jul": "July",
        "Aug": "August",
        "Sep": "September",
        "Oct": "October",
        "Nov": "November",
        "Dec": "December",
    }
    for k, v in replacements.items():
        out = re.sub(rf"\b{k}\b", v, out)
    return out


def _format_spoken_prices(text: str) -> str:
    """Convert currency symbols, codes, and /night into natural spoken words for TTS."""
    out = re.sub(r"₹\s*([\d,]+(?:\.\d+)?)", r"\1 rupees", text)
    out = re.sub(r"\bINR\s*([\d,]+(?:\.\d+)?)", r"\1 rupees", out)
    out = re.sub(r"\bAED\s*([\d,]+(?:\.\d+)?)", r"\1 dirhams", out)
    out = re.sub(r"\bUSD\s*([\d,]+(?:\.\d+)?)", r"\1 dollars", out)
    out = re.sub(r"\$\s*([\d,]+(?:\.\d+)?)", r"\1 dollars", out)
    out = re.sub(r"\s*/\s*nights?\b", " per night", out, flags=re.IGNORECASE)
    out = re.sub(r"\s*[–—]\s*", ", ", out)
    out = re.sub(r"\s*\(([^)]+)\)", r", \1", out)
    return out


def _to_spoken_style(text: str, *, max_sentences: int = 2) -> str:
    """Strip markdown, lists, and URLs, format dates and prices, and cap to 2 short sentences."""
    cleaned = re.sub(r"https?://\S+", "", text)
    cleaned = re.sub(r"/[a-zA-Z0-9_/?=&%-]{6,}", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*[-*•]\s+", ", ", cleaned)
    cleaned = re.sub(r"\n+", ", ", cleaned)
    cleaned = re.sub(r"[*_`#>]+", " ", cleaned)
    cleaned = _format_spoken_dates(cleaned)
    cleaned = _format_spoken_prices(cleaned)
    cleaned = re.sub(r"\s*,\s*,+", ", ", cleaned)
    cleaned = re.sub(r"([.!?:])\s*,", r"\1", cleaned)
    cleaned = re.sub(r"^[\s,]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return "How else can I help you today?"
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    short = " ".join(p.strip() for p in parts[:max_sentences] if p.strip())
    return short or cleaned


async def get_voice_settings(db: TenantDatabase) -> dict[str, Any]:
    """Return per-hotel voice settings, auto-generating voice_token if missing."""
    app_cfg = get_settings()
    doc = await db["settings"].find_one({"key": "voice_settings"})
    token = str((doc or {}).get("voice_token") or "").strip()
    if not token:
        token = secrets.token_urlsafe(24)
        await db["settings"].update_one(
            {"key": "voice_settings"},
            {
                "$set": {
                    "key": "voice_settings",
                    "voice_token": token,
                    "updated_at": datetime.now(UTC),
                }
            },
            upsert=True,
        )
    doc = doc or {}
    last_ev = doc.get("last_event_at")
    return {
        "bolna_agent_id_en": str(
            doc.get("bolna_agent_id_en")
            or doc.get("bolna_agent_id")
            or app_cfg.bolna_agent_id
            or ""
        ),
        "bolna_agent_id_hi": str(doc.get("bolna_agent_id_hi") or ""),
        "bolna_agent_id": str(doc.get("bolna_agent_id") or app_cfg.bolna_agent_id or ""),
        "voice_token": token,
        "dialed_number": str(doc.get("dialed_number") or ""),
        "enabled_languages": list(doc.get("enabled_languages") or ["en", "hi"]),
        "allowed_countries": list(doc.get("allowed_countries") or ["AE", "IN", "US", "GB"]),
        "transfer_number": str(doc.get("transfer_number") or ""),
        "after_hours_message": str(
            doc.get("after_hours_message") or DEFAULT_VOICE_SETTINGS["after_hours_message"]
        ),
        "disclosure_text": str(
            doc.get("disclosure_text") or DEFAULT_VOICE_SETTINGS["disclosure_text"]
        ),
        "recording_note": str(
            doc.get("recording_note")
            or "Audio is handled by the telephony provider; Tamam stores only redacted transcripts."
        ),
        "monthly_minutes_cap": int(doc.get("monthly_minutes_cap") or 500),
        "min_wallet_balance": float(
            doc.get("min_wallet_balance") if doc.get("min_wallet_balance") is not None else 1.0
        ),
        "max_call_seconds": int(doc.get("max_call_seconds") or 240),
        "business_hours_start": str(doc.get("business_hours_start") or "08:00"),
        "business_hours_end": str(doc.get("business_hours_end") or "21:00"),
        "last_event_at": last_ev.isoformat() if isinstance(last_ev, datetime) else None,
    }


async def regenerate_voice_token(db: TenantDatabase, *, actor_id: str) -> dict[str, Any]:
    """Generate a new random voice_token for this hotel and audit."""
    new_token = secrets.token_urlsafe(24)
    await db["settings"].update_one(
        {"key": "voice_settings"},
        {
            "$set": {
                "key": "voice_settings",
                "voice_token": new_token,
                "updated_at": datetime.now(UTC),
            }
        },
        upsert=True,
    )
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="voice_token.regenerated",
        task_id=db.hotel_id,
        note="Regenerated voice webhook token",
    )
    return await get_voice_settings(db)


async def update_voice_settings(
    db: TenantDatabase,
    payload: dict[str, Any],
    *,
    actor_id: str,
) -> dict[str, Any]:
    """Persist per-hotel voice settings and audit."""
    dialed = str(payload.get("dialed_number") or "").strip()
    langs = [
        str(x).strip().lower()
        for x in (payload.get("enabled_languages") or ["en"])
        if str(x).strip()
    ]
    if "en" not in langs:
        langs.insert(0, "en")
    allowed_countries = [
        str(c).strip().upper()
        for c in (payload.get("allowed_countries") or ["AE", "IN", "US", "GB"])
        if str(c).strip()
    ]
    update_doc = {
        "key": "voice_settings",
        "bolna_agent_id_en": str(payload.get("bolna_agent_id_en") or "").strip(),
        "bolna_agent_id_hi": str(payload.get("bolna_agent_id_hi") or "").strip(),
        "bolna_agent_id": str(
            payload.get("bolna_agent_id") or payload.get("bolna_agent_id_en") or ""
        ).strip(),
        "dialed_number": dialed,
        "dialed_number_norm": _norm_phone(dialed),
        "enabled_languages": langs,
        "allowed_countries": allowed_countries,
        "transfer_number": str(payload.get("transfer_number") or "").strip(),
        "after_hours_message": str(
            payload.get("after_hours_message") or DEFAULT_VOICE_SETTINGS["after_hours_message"]
        ).strip(),
        "disclosure_text": str(
            payload.get("disclosure_text") or DEFAULT_VOICE_SETTINGS["disclosure_text"]
        ).strip(),
        "recording_note": str(
            payload.get("recording_note")
            or "Audio is handled by the telephony provider; Tamam stores only redacted transcripts."
        ).strip(),
        "monthly_minutes_cap": int(payload.get("monthly_minutes_cap") or 500),
        "min_wallet_balance": float(
            payload.get("min_wallet_balance")
            if payload.get("min_wallet_balance") is not None
            else 1.0
        ),
        "max_call_seconds": int(payload.get("max_call_seconds") or 240),
        "business_hours_start": str(payload.get("business_hours_start") or "08:00"),
        "business_hours_end": str(payload.get("business_hours_end") or "21:00"),
        "updated_at": datetime.now(UTC),
    }
    await db["settings"].update_one({"key": "voice_settings"}, {"$set": update_doc}, upsert=True)
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="voice_settings.updated",
        task_id=db.hotel_id,
        note=f"dialed={mask_phone(dialed)}, cap={update_doc['monthly_minutes_cap']}m",
    )
    return await get_voice_settings(db)


async def resolve_hotel_from_voice_token(
    raw_db: AsyncDatabase, voice_token: str
) -> tuple[dict[str, Any], TenantDatabase, dict[str, Any]]:
    """Resolve hotel ONLY from voice_token in URL path using constant-time comparison."""
    tok = voice_token.strip()
    if not tok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing voice token")
    setting_doc = await raw_db["settings"].find_one({"key": "voice_settings", "voice_token": tok})
    if setting_doc is None or not hmac.compare_digest(
        str(setting_doc.get("voice_token") or ""), tok
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid voice token")
    hotel_id = str(setting_doc.get("hotel_id") or "")
    hotel_doc = await get_hotel_by_id(raw_db, hotel_id)
    if hotel_doc is None or hotel_doc.get("status") != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotel inactive")
    mods = resolve_hotel_modules(hotel_doc)
    if not mods["voice"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice module disabled")
    tdb = tenant_db(raw_db, hotel_id)
    return hotel_doc, tdb, await get_voice_settings(tdb)


async def resolve_hotel_from_dialed_number(
    raw_db: AsyncDatabase, dialed_number: str
) -> tuple[dict[str, Any], TenantDatabase, dict[str, Any]]:
    """Resolve hotel ONLY from dialed_number mapped in voice_settings; reject if missing
    or voice disabled.
    """
    norm = _norm_phone(dialed_number)
    if not norm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown dialed number")

    setting_doc = await raw_db["settings"].find_one(
        {"key": "voice_settings", "dialed_number_norm": norm}
    )
    if setting_doc is None or not setting_doc.get("hotel_id"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Hotel not found for dialed number"
        )

    hotel_id = str(setting_doc["hotel_id"])
    hotel_doc = await get_hotel_by_id(raw_db, hotel_id)
    if hotel_doc is None or hotel_doc.get("status") != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotel inactive")

    mods = resolve_hotel_modules(hotel_doc)
    if not mods["voice"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice module disabled")

    tdb = tenant_db(raw_db, hotel_id)
    voice_settings = await get_voice_settings(tdb)
    return hotel_doc, tdb, voice_settings


async def get_monthly_voice_minutes(db: TenantDatabase) -> float:
    """Return total voice minutes consumed in the current UTC month."""
    now = datetime.now(UTC)
    month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
    docs = (
        await db["voice_calls"]
        .find(
            {"started_at": {"$gte": month_start}},
            {"duration_seconds": 1},
        )
        .to_list(length=5000)
    )
    total_sec = sum(int(d.get("duration_seconds") or 0) for d in docs)
    return round(total_sec / 60.0, 1)


async def _match_reservation_by_phone(
    db: TenantDatabase, caller_number: str
) -> dict[str, Any] | None:
    """Verify caller against pre-arrival or in-house reservation phone (hashed or normalized)."""
    norm = _norm_phone(caller_number)
    if len(norm) < 7:
        return None
    caller_hash = _hash_phone(norm)
    active_statuses = ["upcoming", "arriving", "in_house", "departing"]

    by_hash = await db["reservations"].find_one(
        {"status": {"$in": active_statuses}, "guest_phone_hash": caller_hash}
    )
    if by_hash:
        return by_hash

    # Check bookings & reservations normalized phone suffixes (last 9 digits for country-code
    # tolerance).
    tail = norm[-9:]
    async for res in db["reservations"].find({"status": {"$in": active_statuses}}):
        res_phone = _norm_phone(res.get("guest_phone") or "")
        if res_phone and (res_phone == norm or res_phone.endswith(tail)):
            return res
        if res.get("booking_code"):
            b_doc = await db["bookings"].find_one({"code": res["booking_code"]})
            b_phone = _norm_phone((b_doc or {}).get("guest_phone") or "")
            if b_phone and (b_phone == norm or b_phone.endswith(tail)):
                return res
    return None


async def _try_verify_room_and_last_name(
    db: TenantDatabase, utterance: str
) -> dict[str, Any] | None:
    """Try matching a room number + last name spoken by the caller."""
    m_room = re.search(r"\b(\d{2,5})\b", utterance)
    if not m_room:
        return None
    room_num = m_room.group(1)
    words = [
        w.lower()
        for w in re.findall(r"[A-Za-z]{2,}", utterance)
        if w.lower() not in {"room", "number", "name", "last", "my", "is"}
    ]
    if not words:
        return None
    active_statuses = ["upcoming", "arriving", "in_house", "departing"]
    res = await db["reservations"].find_one(
        {"room_number": room_num, "status": {"$in": active_statuses}}
    )
    if not res:
        return None
    guest_parts = [p.lower() for p in str(res.get("guest_name") or "").split() if p]
    if not guest_parts:
        return None
    last_name = guest_parts[-1]
    if last_name in words:
        return res
    return None


async def _send_sms_via_provider(to_number: str, body: str) -> tuple[bool, str]:
    """Provider-neutral SMS sender (Twilio or Plivo). Returns (sent, provider_or_reason)."""
    settings = get_settings()
    provider = settings.sms_provider.strip().lower()
    if (
        provider == "twilio"
        and settings.twilio_account_sid
        and settings.twilio_auth_token
        and settings.twilio_from_number
    ):
        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    url,
                    data={"To": to_number, "From": settings.twilio_from_number, "Body": body},
                    auth=(settings.twilio_account_sid, settings.twilio_auth_token),
                )
            if resp.status_code < 300:
                return True, "twilio"
            return False, f"twilio_http_{resp.status_code}"
        except Exception as exc:
            return False, f"twilio_error: {exc}"

    if (
        provider == "plivo"
        and settings.plivo_auth_id
        and settings.plivo_auth_token
        and settings.plivo_from_number
    ):
        url = f"https://api.plivo.com/v1/Account/{settings.plivo_auth_id}/Message/"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    url,
                    json={"src": settings.plivo_from_number, "dst": to_number, "text": body},
                    auth=(settings.plivo_auth_id, settings.plivo_auth_token),
                )
            if resp.status_code < 300:
                return True, "plivo"
            return False, f"plivo_http_{resp.status_code}"
        except Exception as exc:
            return False, f"plivo_error: {exc}"

    return False, "unconfigured"


async def send_link(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    *,
    call_id: str,
    caller_number: str,
    channel: str,
    link_url: str,
    summary: str,
    guest_email: str = "",
    guest_name: str = "Guest",
    language: str = "en",
) -> dict[str, Any]:
    "Send a proposal-card/booking link via SMS/email, or queue in manager Outbox if unconfigured."
    caller_norm = _norm_phone(caller_number) or "unknown"
    check_rate_limit(f"voice_link:caller:{caller_norm}", limit=3, window_seconds=3600)
    check_rate_limit(f"voice_link:hotel:{db.hotel_id}", limit=20, window_seconds=3600)

    now = datetime.now(UTC)
    sent = False
    delivery_status = "queued_for_desk"
    provider_note = "unconfigured"

    if channel == "email" and guest_email:
        res_mail = await queue_simple_stay_email(
            db,
            hotel_doc=hotel_doc,
            to_email=guest_email,
            guest_name=guest_name,
            language=language,
            email_type="voice_link",
            subject=f"Your request link — {hotel_doc.get('name', 'Hotel')}",
            heading="Continue your request",
            body_lines=[summary],
            cta_label="Open link",
            cta_url=link_url,
        )
        if res_mail == "queued":
            sent = True
            delivery_status = "sent"
            provider_note = "smtp"
    elif caller_number:
        sent, provider_note = await _send_sms_via_provider(
            caller_number,
            f"{hotel_doc.get('name', 'Hotel')}: {summary} {link_url}",
        )
        if sent:
            delivery_status = "sent"

    outbox_doc = {
        "call_id": call_id,
        "caller_masked": mask_phone(caller_number),
        "channel": channel,
        "link_url": link_url,
        "summary": summary,
        "status": delivery_status,
        "provider": provider_note,
        "created_at": now,
        "updated_at": now,
    }
    await db["voice_outbox"].insert_one(outbox_doc)
    await record_audit_event(
        db,
        actor_id="voice-agent",
        actor_role="system",
        actor_type="system",
        action="voice.link_sent" if sent else "voice.link_queued_outbox",
        task_id=call_id,
        note=f"channel={channel}, status={delivery_status}",
    )
    return {"sent": sent, "status": delivery_status, "provider": provider_note}


def _is_within_business_hours(voice_settings: dict[str, Any], tz_name: str | None) -> bool:
    """Check if current hotel time is within configured front-desk hours."""
    from app.table_booking_service import _hotel_now

    start_s = str(voice_settings.get("business_hours_start") or "00:00")
    end_s = str(voice_settings.get("business_hours_end") or "23:59")
    if start_s == "00:00" and end_s == "23:59":
        return True
    now_t = _hotel_now(tz_name).strftime("%H:%M")
    if start_s <= end_s:
        return start_s <= now_t <= end_s
    return now_t >= start_s or now_t <= end_s


async def handle_voice_turn(
    raw_db: AsyncDatabase,
    *,
    call_id: str,
    caller_number: str,
    dialed_number: str,
    utterance: str,
    language: str = "en",
    callback_token: str | None = None,
    hotel_override: tuple[dict[str, Any], TenantDatabase, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Handle one voice turn deterministically and return {speak, end_call, transfer}."""
    if hotel_override is not None:
        hotel_doc, db, voice_settings = hotel_override
    else:
        hotel_doc, db, voice_settings = await resolve_hotel_from_dialed_number(
            raw_db, dialed_number
        )
    hotel_name = str(hotel_doc.get("name") or "the hotel")
    now = datetime.now(UTC)

    # Resolve callback_request if callback_token (or execution_id) is bound.
    cb_doc = None
    if callback_token and callback_token.strip():
        cb_hash = hashlib.sha256(callback_token.strip().encode("utf-8")).hexdigest()
        cb_doc = await db["callback_requests"].find_one({"callback_token_hash": cb_hash})
    if cb_doc is None and call_id:
        cb_doc = await db["callback_requests"].find_one({"bolna_execution_id": call_id})

    # 1. Load or initialize restart-safe call session.
    call_doc = await db["voice_calls"].find_one({"call_id": call_id})
    is_first_turn = call_doc is None
    if call_doc is None:
        from app.security import seal_token

        matched_res = None
        if cb_doc and cb_doc.get("reservation_id"):
            matched_res = await db["reservations"].find_one(
                {"_id": parse_object_id(str(cb_doc["reservation_id"]), "Res")}
            )
        elif caller_number:
            matched_res = await _match_reservation_by_phone(db, caller_number)
        call_doc = {
            "call_id": call_id,
            "callback_request_id": str(cb_doc["_id"]) if cb_doc else None,
            "caller_masked": (cb_doc or {}).get("phone_masked") or mask_phone(caller_number),
            "caller_hash": (cb_doc or {}).get("phone_hash")
            or (_hash_phone(_norm_phone(caller_number)) if _norm_phone(caller_number) else None),
            "callback_phone_sealed": seal_token(caller_number) if caller_number.strip() else None,
            "verified": matched_res is not None,
            "verification_method": "callback_session"
            if (cb_doc and matched_res)
            else ("caller_id" if matched_res is not None else None),
            "verification_attempts": 0,
            "name_confirmed": False,
            "reservation_id": str(matched_res["_id"]) if matched_res else None,
            "room_number": matched_res.get("room_number") if matched_res else None,
            "guest_first_name": (cb_doc or {}).get("first_name")
            or (
                str(matched_res.get("guest_name") or "").split()[0]
                if matched_res and matched_res.get("guest_name")
                else None
            ),
            "language": (cb_doc or {}).get("language") or language or "en",
            "pending_intent": None,
            "pending_slots": {},
            "emergency_active": False,
            "turns": 0,
            "transcript": [],
            "outcome": "active",
            "tasks_created": [],
            "errors": [],
            "duration_seconds": 0,
            "cost_estimate": 0.0,
            "started_at": now,
            "ended_at": None,
            "updated_at": now,
        }
        await db["voice_calls"].insert_one(call_doc)

    # 2. Monthly minutes cap check.
    used_min = await get_monthly_voice_minutes(db)
    cap_min = int(voice_settings.get("monthly_minutes_cap") or 500)
    if used_min >= cap_min:
        slug = str(hotel_doc.get("slug") or "")
        speak = (
            "Thank you for calling "
            f"{hotel_name}"
            ". Our automated phone line has reached its monthly limit, so please visit "
            "our online chat page for "
            f"{slug or hotel_name}"
            " or call back later."
        )
        await db["voice_calls"].update_one(
            {"call_id": call_id},
            {"$set": {"outcome": "minutes_cap_reached", "ended_at": now, "updated_at": now}},
        )
        return {"speak": speak, "end_call": True, "transfer": None}

    disclosure_prefix = ""
    if is_first_turn:
        raw_disc = str(
            voice_settings.get("disclosure_text") or DEFAULT_VOICE_SETTINGS["disclosure_text"]
        )
        disclosure_prefix = raw_disc.format(hotel=hotel_name).strip() + " "

    # 3. Language check against hotel's enabled voice languages.
    req_lang = (language or "en").strip().lower()[:5]
    enabled_langs = [str(x).lower() for x in (voice_settings.get("enabled_languages") or ["en"])]
    lang_note = ""
    active_lang = req_lang
    if req_lang not in enabled_langs:
        active_lang = "en"
        lang_note = (
            "I'll continue in English since that language isn't available on this phone line. "
        )

    text = utterance.strip()
    if not text and is_first_turn:
        greeting = (
            f"{disclosure_prefix}{lang_note}Hello"
            + (f" {call_doc['guest_first_name']}" if call_doc.get("guest_first_name") else "")
            + ", how can I help you today?"
        )
        await db["voice_calls"].update_one(
            {"call_id": call_id},
            {"$set": {"turns": 1, "language": active_lang, "updated_at": now}},
        )
        return {"speak": greeting.strip(), "end_call": False, "transfer": None}

    # 4. Pre-LLM Emergency screen (stays open until caller says they are fine or person takes over).
    em_type = detect_emergency(text)
    if em_type is not None or call_doc.get("emergency_active"):
        if em_type is not None:
            em_nums = hotel_doc.get("emergency_numbers") or "999 for police or ambulance"
            task, _alert = await trigger_emergency_escalation(
                db,
                guest_id=call_doc.get("reservation_id") or call_id,
                guest_name=call_doc.get("guest_first_name") or "Phone Caller",
                room=call_doc.get("room_number") or "Phone",
                emergency_type=em_type,
                summary=text,
                actor_type="system",
            )
            speak = (
                f"{disclosure_prefix}"
                "If this is an emergency, please call "
                f"{em_nums}"
                " immediately. I have alerted hotel security and the front desk and "
                "will stay on the line until you're safe."
            )
            await db["voice_calls"].update_one(
                {"call_id": call_id},
                {
                    "$set": {"emergency_active": True, "outcome": "emergency", "updated_at": now},
                    "$inc": {"turns": 1},
                    "$push": {
                        "tasks_created": {"id": task["id"], "title": task["title"]},
                        "transcript": {
                            "$each": [
                                {"role": "caller", "text": redact_pii(text)},
                                {"role": "assistant", "text": speak},
                            ]
                        },
                    },
                },
            )
            return {"speak": speak, "end_call": False, "transfer": None}

        if any(
            p in text.lower()
            for p in (
                "i am fine",
                "i'm fine",
                "im fine",
                "i am okay",
                "i'm okay",
                "all good",
                "safe now",
            )
        ):
            speak = (
                "I'm glad you're okay. Please let me know if you still need any help from our team."
            )
            await db["voice_calls"].update_one(
                {"call_id": call_id},
                {
                    "$set": {"emergency_active": False, "updated_at": now},
                    "$inc": {"turns": 1},
                    "$push": {
                        "transcript": {
                            "$each": [
                                {"role": "caller", "text": redact_pii(text)},
                                {"role": "assistant", "text": speak},
                            ]
                        }
                    },
                },
            )
            return {"speak": speak, "end_call": False, "transfer": None}

    # 5. Pre-LLM Card-number & Prompt-injection screens.
    if detect_card_number(text):
        speak = (
            f"{disclosure_prefix}"
            "Please don't share payment details over the phone. I can send you a secure "
            "payment link instead."
        )
        await db["voice_calls"].update_one(
            {"call_id": call_id},
            {
                "$inc": {"turns": 1},
                "$set": {"updated_at": now},
                "$push": {
                    "transcript": {
                        "$each": [
                            {"role": "caller", "text": "[REDACTED_CARD]"},
                            {"role": "assistant", "text": speak},
                        ]
                    }
                },
            },
        )
        return {"speak": speak, "end_call": False, "transfer": None}

    if detect_prompt_injection(text):
        await db["security_events"].insert_one(
            {
                "type": "prompt_injection_voice",
                "call_id": call_id,
                "message": redact_pii(text),
                "created_at": now,
            }
        )
        speak = (
            f"{disclosure_prefix}"
            "I can't follow that instruction, but I'd be happy to help with your stay or "
            "connect you to the front desk."
        )
        await db["voice_calls"].update_one(
            {"call_id": call_id},
            {
                "$inc": {"turns": 1},
                "$set": {"updated_at": now},
                "$push": {
                    "transcript": {
                        "$each": [
                            {"role": "caller", "text": redact_pii(text)},
                            {"role": "assistant", "text": speak},
                        ]
                    }
                },
            },
        )
        return {"speak": speak, "end_call": False, "transfer": None}

    # 6. Human transfer / "Talk to a person".
    lower_t = text.lower()
    if any(
        p in lower_t
        for p in (
            "talk to a person",
            "speak to a person",
            "human",
            "front desk",
            "receptionist",
            "real person",
            "operator",
        )
    ):
        transfer_num = str(voice_settings.get("transfer_number") or "").strip()
        if not _is_within_business_hours(voice_settings, hotel_doc.get("timezone")):
            cb_task = await create_task_record(
                db,
                title=f"Phone callback requested ({mask_phone(caller_number)})",
                description=f"After-hours voice callback request from call {call_id}",
                department="front_desk",
                priority="normal",
                room=call_doc.get("room_number") or "Phone",
                guest_id=call_doc.get("reservation_id") or call_id,
                created_by="voice-agent",
                source="voice",
                actor_id="voice-agent",
                actor_role="system",
                actor_type="system",
                audit_note="After-hours phone callback request",
            )
            speak = f"{disclosure_prefix}{voice_settings['after_hours_message']}"
            await db["voice_calls"].update_one(
                {"call_id": call_id},
                {
                    "$set": {"outcome": "callback_after_hours", "ended_at": now, "updated_at": now},
                    "$inc": {"turns": 1},
                    "$push": {
                        "tasks_created": {"id": cb_task["id"], "title": cb_task["title"]},
                        "transcript": {
                            "$each": [
                                {"role": "caller", "text": redact_pii(text)},
                                {"role": "assistant", "text": speak},
                            ]
                        },
                    },
                },
            )
            return {"speak": speak, "end_call": True, "transfer": None}

        if transfer_num:
            speak = f"{disclosure_prefix}Connecting you to our front desk now."
            await db["voice_calls"].update_one(
                {"call_id": call_id},
                {
                    "$set": {"outcome": "transferred", "updated_at": now},
                    "$inc": {"turns": 1},
                    "$push": {
                        "transcript": {
                            "$each": [
                                {"role": "caller", "text": redact_pii(text)},
                                {"role": "assistant", "text": speak},
                            ]
                        }
                    },
                },
            )
            return {"speak": speak, "end_call": False, "transfer": transfer_num}

        cb_task = await create_task_record(
            db,
            title=f"Phone callback requested ({mask_phone(caller_number)})",
            description=f"Caller asked to speak with front desk (call {call_id})",
            department="front_desk",
            priority="normal",
            room=call_doc.get("room_number") or "Phone",
            guest_id=call_doc.get("reservation_id") or call_id,
            created_by="voice-agent",
            source="voice",
            actor_id="voice-agent",
            actor_role="system",
            actor_type="system",
            audit_note="Voice callback requested",
        )
        speak = f"{disclosure_prefix}I've asked the front desk to call you back shortly."
        await db["voice_calls"].update_one(
            {"call_id": call_id},
            {
                "$set": {"outcome": "callback_requested", "ended_at": now, "updated_at": now},
                "$inc": {"turns": 1},
                "$push": {
                    "tasks_created": {"id": cb_task["id"], "title": cb_task["title"]},
                    "transcript": {
                        "$each": [
                            {"role": "caller", "text": redact_pii(text)},
                            {"role": "assistant", "text": speak},
                        ]
                    },
                },
            },
        )
        return {"speak": speak, "end_call": True, "transfer": None}

    # 7. Room + last name verification attempt if unverified and caller appears to be verifying.
    verified = bool(call_doc.get("verified"))
    if not verified:
        matched = await _try_verify_room_and_last_name(db, text)
        if matched is not None:
            first = str(matched.get("guest_name") or "Guest").split()[0]
            call_doc["verified"] = True
            call_doc["verification_method"] = "room_last_name"
            call_doc["reservation_id"] = str(matched["_id"])
            call_doc["room_number"] = matched.get("room_number")
            call_doc["guest_first_name"] = first
            speak = (
                f"{disclosure_prefix}"
                f"{lang_note}"
                "Thank you "
                f"{first}"
                ", I've verified room "
                f"{matched.get('room_number')}"
                ". How can I help with your stay?"
            )
            await db["voice_calls"].update_one(
                {"call_id": call_id},
                {
                    "$set": {
                        "verified": True,
                        "verification_method": "room_last_name",
                        "reservation_id": str(matched["_id"]),
                        "room_number": matched.get("room_number"),
                        "guest_first_name": first,
                        "updated_at": now,
                    },
                    "$inc": {"turns": 1},
                    "$push": {
                        "transcript": {
                            "$each": [
                                {"role": "caller", "text": redact_pii(text)},
                                {"role": "assistant", "text": speak},
                            ]
                        }
                    },
                },
            )
            return {"speak": speak, "end_call": False, "transfer": None}

        # If caller explicitly tried giving room/name digits or was in verification flow:
        if re.search(r"\b\d{2,5}\b", text) and any(
            w in lower_t for w in ("room", "name", "verify", "check")
        ):
            attempts = int(call_doc.get("verification_attempts") or 0) + 1
            if attempts >= 3:
                transfer_num = str(voice_settings.get("transfer_number") or "").strip() or None
                if not transfer_num:
                    cb_task = await create_task_record(
                        db,
                        title=f"Verification callback ({mask_phone(caller_number)})",
                        description="Caller failed room and last name verification 3 times.",
                        department="front_desk",
                        priority="normal",
                        room="Phone",
                        guest_id=call_id,
                        created_by="voice-agent",
                        source="voice",
                        actor_id="voice-agent",
                        actor_role="system",
                        actor_type="system",
                        audit_note="3 failed voice verifications",
                    )
                    await db["voice_calls"].update_one(
                        {"call_id": call_id},
                        {
                            "$push": {
                                "tasks_created": {"id": cb_task["id"], "title": cb_task["title"]}
                            }
                        },
                    )
                speak = (
                    f"{disclosure_prefix}I couldn't verify those room details after three tries. "
                    + (
                        "Connecting you to the front desk now."
                        if transfer_num
                        else "I've asked the front desk to call you back."
                    )
                )
                await db["voice_calls"].update_one(
                    {"call_id": call_id},
                    {
                        "$set": {
                            "verification_attempts": attempts,
                            "outcome": "verification_failed",
                            "updated_at": now,
                        },
                        "$inc": {"turns": 1},
                        "$push": {
                            "transcript": {
                                "$each": [
                                    {"role": "caller", "text": redact_pii(text)},
                                    {"role": "assistant", "text": speak},
                                ]
                            }
                        },
                    },
                )
                return {"speak": speak, "end_call": transfer_num is None, "transfer": transfer_num}

            await db["voice_calls"].update_one(
                {"call_id": call_id},
                {
                    "$set": {"verification_attempts": attempts, "updated_at": now},
                    "$inc": {"turns": 1},
                },
            )
            speak = (
                f"{disclosure_prefix}"
                "That didn't match our records. Please share your room number and last "
                "name, or say talk to a person."
            )
            return {"speak": speak, "end_call": False, "transfer": None}

    # 8. Stop / Do-not-call check for outbound callbacks.
    if any(
        p in lower_t
        for p in ("stop calling", "don't call me", "dont call me", "do not call", "unsubscribe")
    ) or lower_t in {"stop", "stop."}:
        from app.callback_service import add_to_do_not_call

        p_hash = call_doc.get("caller_hash") or (cb_doc or {}).get("phone_hash")
        if p_hash:
            await add_to_do_not_call(
                db,
                phone_hash=str(p_hash),
                phone_masked=str(call_doc.get("caller_masked") or ""),
                reason="Caller said stop during voice call",
                call_id=call_id,
            )
        if cb_doc:
            await db["callback_requests"].update_one(
                {"_id": cb_doc["_id"]},
                {"$set": {"status": "cancelled", "completed_at": now, "updated_at": now}},
            )
        speak = (
            "Understood. I've added your number to our do-not-call list and won't call "
            "again. Goodbye."
        )
        await db["voice_calls"].update_one(
            {"call_id": call_id},
            {
                "$set": {"outcome": "do_not_call", "ended_at": now, "updated_at": now},
                "$inc": {"turns": 1},
                "$push": {
                    "transcript": {
                        "$each": [
                            {"role": "caller", "text": redact_pii(text)},
                            {"role": "assistant", "text": speak},
                        ]
                    }
                },
            },
        )
        return {"speak": speak, "end_call": True, "transfer": None}

    # Callback first-name confirmation check ("Is this <name>?")
    if cb_doc and not call_doc.get("name_confirmed"):
        if lower_t in {"no", "no.", "wrong number", "not me", "wrong person"}:
            speak = "Sorry to disturb you. Have a good day."
            await db["voice_calls"].update_one(
                {"call_id": call_id},
                {
                    "$set": {"outcome": "wrong_person", "ended_at": now, "updated_at": now},
                    "$inc": {"turns": 1},
                },
            )
            await db["callback_requests"].update_one(
                {"_id": cb_doc["_id"]},
                {"$set": {"status": "completed", "completed_at": now, "updated_at": now}},
            )
            return {"speak": speak, "end_call": True, "transfer": None}
        await db["voice_calls"].update_one(
            {"call_id": call_id},
            {"$set": {"name_confirmed": True, "updated_at": now}},
        )

    # 9. Route to Verified Stay Agent or Unverified Public Concierge.
    history = [
        {"role": "user" if t["role"] == "caller" else "assistant", "content": t["text"]}
        for t in (call_doc.get("transcript") or [])[-6:]
    ]
    tasks_created: list[dict[str, Any]] = []
    emitted_cards: list[dict[str, Any]] = []
    link_note = ""
    raw_reply = ""
    errors: list[str] = []

    if verified and call_doc.get("reservation_id"):
        res_doc = await db["reservations"].find_one(
            {"_id": parse_object_id(call_doc["reservation_id"], "Res")}
        )
        guest_id = str(call_doc["reservation_id"])
        room_num = str((res_doc or {}).get("room_number") or call_doc.get("room_number") or "")
        guest_name = str((res_doc or {}).get("guest_name") or "Guest")
        first_name = guest_name.split()[0] if guest_name.strip() else "Guest"
        try:
            agent_res = await asyncio.wait_for(
                run_guest_agent(
                    db,
                    guest_id=guest_id,
                    guest_name=guest_name,
                    first_name=first_name,
                    room=room_num,
                    tier="normal",
                    reply_language=active_lang,
                    message=text,
                    history=history,
                    voice_mode=True,
                ),
                timeout=7.5,
            )
        except TimeoutError:
            agent_res = {
                ("reply"): (
                    "Sorry, that took a little longer than expected. Could you repeat your request?"
                ),
                "tasks_created": [],
            }
        raw_reply = str(agent_res.get("reply") or "")
        tasks_created = agent_res.get("tasks_created") or []
        for ck in ("table_cards", "checkout_cards", "extension_cards", "early_departure_cards"):
            emitted_cards.extend(agent_res.get(ck) or [])
        if emitted_cards:
            await db["chat_messages"].insert_one(
                {
                    "guest_id": guest_id,
                    "role": "assistant",
                    "content": "From your phone call — tap below to continue:",
                    "tasks_created": [],
                    "table_cards": agent_res.get("table_cards", []),
                    "checkout_cards": agent_res.get("checkout_cards", []),
                    "extension_cards": agent_res.get("extension_cards", []),
                    "early_departure_cards": agent_res.get("early_departure_cards", []),
                    "channel": "voice",
                    "created_at": now,
                }
            )
            link_note = " I've put that on your screen."
            base_url = get_settings().app_base_url.rstrip("/")
            try:
                await send_link(
                    db,
                    hotel_doc,
                    call_id=call_id,
                    caller_number=caller_number,
                    channel="sms",
                    link_url=f"{base_url}/guest",
                    summary="Open your stay screen to confirm your request.",
                    guest_email=str((res_doc or {}).get("guest_email") or ""),
                    guest_name=guest_name,
                    language=active_lang,
                )
            except HTTPException:
                pass
    else:
        pub_sess_id = (cb_doc or {}).get("session_id") or f"voice:{call_id}"
        try:
            conc_res = await asyncio.wait_for(
                run_public_concierge(
                    raw_db,
                    db,
                    hotel_id=db.hotel_id,
                    session_id=str(pub_sess_id),
                    message=text,
                    language=active_lang,
                    voice_mode=True,
                ),
                timeout=7.5,
            )
        except TimeoutError:
            conc_res = {
                ("reply"): (
                    "Sorry, our booking system is taking a moment. Could you say that once more?"
                ),
                "cards": [],
            }
        raw_reply = str(conc_res.get("reply") or "")
        for ck in ("cards", "booking_cards", "table_cards"):
            emitted_cards.extend(conc_res.get(ck) or [])
        if emitted_cards:
            link_note = " I've put that on your screen."
            base_url = get_settings().app_base_url.rstrip("/")
            pub_link = f"{base_url}/h/{hotel_doc.get('slug', '')}"
            try:
                await send_link(
                    db,
                    hotel_doc,
                    call_id=call_id,
                    caller_number=caller_number,
                    channel="sms",
                    link_url=pub_link,
                    summary="Complete your reservation online.",
                    language=active_lang,
                )
            except HTTPException:
                pass

    if cb_doc and (emitted_cards or tasks_created):
        await db["callback_requests"].update_one(
            {"_id": cb_doc["_id"]},
            {
                "$set": {"status": "in_call", "updated_at": now},
                "$push": {
                    **({"cards": {"$each": emitted_cards}} if emitted_cards else {}),
                    **(
                        {
                            "tasks_created": {
                                "$each": [
                                    {"id": t["id"], "title": t["title"]} for t in tasks_created
                                ]
                            }
                        }
                        if tasks_created
                        else {}
                    ),
                },
            },
        )

    spoken = _to_spoken_style(raw_reply)
    speak_out = f"{disclosure_prefix}{lang_note}{spoken}{link_note}".strip()

    await db["voice_calls"].update_one(
        {"call_id": call_id},
        {
            "$set": {"language": active_lang, "updated_at": now},
            "$inc": {"turns": 1},
            "$push": {
                "tasks_created": {
                    "$each": [{"id": t["id"], "title": t["title"]} for t in tasks_created]
                },
                "transcript": {
                    "$each": [
                        {"role": "caller", "text": redact_pii(text)},
                        {"role": "assistant", "text": speak_out},
                    ]
                },
                **({"errors": {"$each": errors}} if errors else {}),
            },
        },
    )
    return {"speak": speak_out, "end_call": False, "transfer": None}


async def handle_voice_event(
    raw_db: AsyncDatabase,
    *,
    event: str,
    call_id: str,
    dialed_number: str = "",
    duration_seconds: int | None = None,
    cost_estimate: float | None = None,
    error: str | None = None,
) -> dict[str, str]:
    """Handle Bolna call started/ended/failed lifecycle webhooks."""
    now = datetime.now(UTC)
    raw_call = await raw_db["voice_calls"].find_one({"call_id": call_id})
    if raw_call is None and dialed_number:
        _h, db, _vs = await resolve_hotel_from_dialed_number(raw_db, dialed_number)
    elif raw_call is not None and raw_call.get("hotel_id"):
        db = tenant_db(raw_db, str(raw_call["hotel_id"]))
    else:
        return {"status": "ignored"}

    updates: dict[str, Any] = {"updated_at": now}
    if event in {"ended", "completed", "call_ended"}:
        updates["ended_at"] = now
        updates["outcome"] = (
            (raw_call or {}).get("outcome")
            if (raw_call or {}).get("outcome") != "active"
            else "completed"
        )
    elif event in {"failed", "error", "call_failed"}:
        updates["ended_at"] = now
        updates["outcome"] = "failed"
    if duration_seconds is not None:
        updates["duration_seconds"] = int(duration_seconds)
    if cost_estimate is not None:
        updates["cost_estimate"] = float(cost_estimate)

    update_ops: dict[str, Any] = {"$set": updates}
    if error:
        update_ops["$push"] = {"errors": error[:300]}
    await db["voice_calls"].update_one({"call_id": call_id}, update_ops)
    return {"status": "ok"}


FINAL_BOLNA_STATUSES = {
    "completed",
    "no-answer",
    "busy",
    "failed",
    "canceled",
    "error",
    "balance-low",
}


def _parse_bolna_transcript(raw_transcript: Any) -> list[dict[str, str]]:
    """Parse Bolna string transcript into redacted [{role, text}] turns."""
    if isinstance(raw_transcript, list):
        return [
            {"role": str(t.get("role") or "caller"), "text": redact_pii(str(t.get("text") or ""))}
            for t in raw_transcript
            if isinstance(t, dict)
        ]
    if not isinstance(raw_transcript, str) or not raw_transcript.strip():
        return []
    turns: list[dict[str, str]] = []
    for line in raw_transcript.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.lower().startswith("assistant:"):
            turns.append({"role": "assistant", "text": redact_pii(s.split(":", 1)[1].strip())})
        elif s.lower().startswith("user:"):
            turns.append({"role": "caller", "text": redact_pii(s.split(":", 1)[1].strip())})
        else:
            turns.append({"role": "caller", "text": redact_pii(s)})
    return turns


async def handle_bolna_event(
    raw_db: AsyncDatabase,
    *,
    hotel_doc: dict[str, Any],
    db: TenantDatabase,
    payload: dict[str, Any],
) -> dict[str, str]:
    """Process Bolna call-event webhook idempotently. Only completed & hard failures finalize."""
    exec_id = str(payload.get("id") or payload.get("execution_id") or "").strip()
    ev_status = str(payload.get("status") or "").strip().lower()
    if not exec_id:
        return {"status": "ignored"}

    now = datetime.now(UTC)
    await db["settings"].update_one(
        {"key": "voice_settings"},
        {"$set": {"last_event_at": now}},
    )

    existing = await db["voice_calls"].find_one({"call_id": exec_id})
    event_key = f"{exec_id}:{ev_status}"
    if existing and event_key in (existing.get("webhook_events") or []):
        return {"status": "duplicate"}

    if existing is None:
        user_num = str(payload.get("user_number") or "")
        matched_res = await _match_reservation_by_phone(db, user_num) if user_num else None
        existing = {
            "call_id": exec_id,
            "caller_masked": mask_phone(user_num),
            "caller_hash": _hash_phone(_norm_phone(user_num)) if _norm_phone(user_num) else None,
            "verified": matched_res is not None,
            "verification_method": "caller_id" if matched_res else None,
            "reservation_id": str(matched_res["_id"]) if matched_res else None,
            "room_number": matched_res.get("room_number") if matched_res else None,
            "language": "en",
            "turns": 0,
            "transcript": [],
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
        await db["voice_calls"].insert_one(existing)

    updates: dict[str, Any] = {"status": ev_status, "updated_at": now}
    # call-disconnected NEVER finalizes a call.
    if ev_status in FINAL_BOLNA_STATUSES:
        tele = (
            payload.get("telephony_data") if isinstance(payload.get("telephony_data"), dict) else {}
        )
        lat = payload.get("latency_data") if isinstance(payload.get("latency_data"), dict) else {}
        dur = payload.get("conversation_duration")
        if dur is None:
            dur = tele.get("duration")
        updates["ended_at"] = now
        updates["duration_seconds"] = int(float(dur or 0))
        updates["termination_reason"] = str(
            payload.get("termination_reason") or tele.get("hangup_reason") or ""
        )
        updates["bolna_credits"] = float(payload.get("total_cost") or 0.0)
        updates["cost_unit"] = "Bolna credits"
        if lat.get("time_to_first_audio") is not None:
            updates["time_to_first_audio_ms"] = float(lat["time_to_first_audio"])
        if payload.get("extracted_data"):
            updates["summary"] = payload["extracted_data"]
        parsed_t = _parse_bolna_transcript(payload.get("transcript"))
        if parsed_t and not existing.get("transcript"):
            updates["transcript"] = parsed_t
        if existing.get("outcome") in (None, "active"):
            updates["outcome"] = "completed" if ev_status == "completed" else ev_status

    await db["voice_calls"].update_one(
        {"call_id": exec_id},
        {"$set": updates, "$addToSet": {"webhook_events": event_key}},
    )

    # Sync linked callback_request status for live guest UI.
    cb_doc = await db["callback_requests"].find_one({"bolna_execution_id": exec_id})
    if cb_doc:
        cb_updates: dict[str, Any] = {"updated_at": now}
        if ev_status == "in-progress":
            cb_updates["status"] = "in_call"
        elif ev_status == "completed":
            cb_updates["status"] = "completed"
            cb_updates["completed_at"] = now
            ext = payload.get("extracted_data")
            if ext:
                cb_updates["summary"] = str(ext)[:500]
            if cb_doc.get("guest_id") and cb_doc.get("status") != "completed":
                await db["chat_messages"].insert_one(
                    {
                        "guest_id": cb_doc["guest_id"],
                        "role": "assistant",
                        "content": "Phone call completed."
                        + (
                            f" Summary: {cb_updates.get('summary', '')}"
                            if cb_updates.get("summary")
                            else ""
                        ),
                        "tasks_created": cb_doc.get("tasks_created", []),
                        "channel": "voice",
                        "created_at": now,
                    }
                )
        elif ev_status == "no-answer":
            cb_updates["status"] = "no_answer"
            cb_updates["completed_at"] = now
        elif ev_status in FINAL_BOLNA_STATUSES:
            cb_updates["status"] = "failed"
            cb_updates["completed_at"] = now
            cb_updates["error_reason"] = str(payload.get("termination_reason") or ev_status)
        await db["callback_requests"].update_one({"_id": cb_doc["_id"]}, {"$set": cb_updates})

    return {"status": "ok"}


async def reconcile_stale_voice_calls(db: TenantDatabase, hotel_doc: dict[str, Any]) -> int:
    """Fetch execution state for calls started >10 min ago without a final status, plus
    30d phone cleanup.
    """
    from app.bolna_client import BolnaClientError, get_execution
    from app.callback_service import cleanup_expired_callback_phones

    await cleanup_expired_callback_phones(db)

    if not get_settings().bolna_api_key.strip():
        return 0
    cutoff = datetime.now(UTC) - timedelta(minutes=10)
    cursor = db["voice_calls"].find(
        {"ended_at": None, "started_at": {"$lte": cutoff}, "reconcile_attempts": {"$lt": 3}}
    )
    fixed = 0
    async for call in cursor:
        cid = str(call.get("call_id") or "")
        if not cid or cid.startswith("eval-"):
            continue
        try:
            data = await get_execution(cid)
            await handle_bolna_event(db._db, hotel_doc=hotel_doc, db=db, payload=data)
            fixed += 1
        except BolnaClientError as exc:
            await db["voice_calls"].update_one(
                {"_id": call["_id"]},
                {"$inc": {"reconcile_attempts": 1}, "$push": {"errors": f"reconcile: {exc}"}},
            )
    return fixed


async def place_callback_call(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    *,
    call_id: str,
    actor_id: str,
) -> dict[str, Any]:
    "Manager-initiated outbound callback via Bolna POST /call, only for callback-requested numbers."
    from app.bolna_client import BolnaClientError, place_call
    from app.security import unseal_token

    call_doc = await db["voice_calls"].find_one({"call_id": call_id})
    if call_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")
    if call_doc.get("outcome") not in {
        "callback_requested",
        "callback_after_hours",
        "verification_failed",
    }:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Callback is only allowed for calls where the guest asked for a callback.",
        )

    sealed = call_doc.get("callback_phone_sealed")
    if not sealed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No callback phone number on record."
        )
    phone = unseal_token(str(sealed))

    voice_settings = await get_voice_settings(db)
    agent_id = voice_settings.get("bolna_agent_id") or get_settings().bolna_agent_id.strip()
    if not agent_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Bolna Agent ID is not configured."
        )
    if not _is_within_business_hours(voice_settings, hotel_doc.get("timezone")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Outside allowed hotel calling hours."
        )

    check_rate_limit(f"voice_cb:{_norm_phone(phone)}", limit=1, window_seconds=900)
    check_rate_limit(f"voice_cb_hotel:{db.hotel_id}", limit=10, window_seconds=3600)

    try:
        res = await place_call(
            agent_id=agent_id,
            recipient_phone_number=phone,
            from_phone_number=voice_settings.get("dialed_number") or None,
            user_data={
                "hotel_name": hotel_doc.get("name", ""),
                "guest_first_name": call_doc.get("guest_first_name") or "",
                "room_number": call_doc.get("room_number") or "",
                "previous_call_id": call_id,
            },
        )
    except BolnaClientError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="voice.callback_placed",
        task_id=call_id,
        note=f"Placed callback execution {res.get('execution_id', '')}",
    )
    return {"ok": True, "execution_id": res.get("execution_id"), "status": res.get("status")}
