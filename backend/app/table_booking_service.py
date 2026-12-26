"""B6 Deterministic Table Booking Engine for hotel restaurants."""

import hashlib
import re
import secrets
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import OperationFailure

from app.config import get_settings
from app.public_service import check_rate_limit
from app.safety import mask_email, mask_phone
from app.task_service import create_task_record, parse_object_id, record_audit_event
from app.tenant import TenantDatabase, tenant_db

ACTIVE_TABLE_STATUSES = {"requested", "confirmed", "seated"}
NON_BLOCKING_TABLE_STATUSES = {"declined", "cancelled", "completed", "no_show"}
COVER_KPI_STATUSES = {"confirmed", "seated", "completed"}
WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _generate_table_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    suffix = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"TBL-{suffix}"


def _utc_iso(dt: Any) -> str | None:
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat()
    return None


_FALLBACK_OFFSETS: dict[str, timezone] = {
    "Asia/Dubai": timezone(timedelta(hours=4)),
    "Asia/Calcutta": timezone(timedelta(hours=5, minutes=30)),
    "Asia/Kolkata": timezone(timedelta(hours=5, minutes=30)),
}


def _hotel_tz(hotel_doc: dict[str, Any] | str | None) -> tzinfo:
    if isinstance(hotel_doc, str):
        tz_name = hotel_doc.strip() or "Asia/Dubai"
    else:
        tz_name = str((hotel_doc or {}).get("timezone") or "Asia/Dubai").strip() or "Asia/Dubai"
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        if tz_name in _FALLBACK_OFFSETS:
            return _FALLBACK_OFFSETS[tz_name]
        try:
            return ZoneInfo("Asia/Dubai")
        except ZoneInfoNotFoundError:
            return _FALLBACK_OFFSETS["Asia/Dubai"]


def _hotel_now(hotel_doc: dict[str, Any] | str | None) -> datetime:
    return datetime.now(_hotel_tz(hotel_doc))


def _restaurant_rules(rest_doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "auto_confirm": bool(rest_doc.get("auto_confirm", True)),
        "min_lead_hours": int(rest_doc.get("min_lead_hours", 2)),
        "cancel_cutoff_hours": int(rest_doc.get("cancel_cutoff_hours", 2)),
        "max_party_size": int(rest_doc.get("max_party_size", 8)),
        "approval_above_party": int(rest_doc.get("approval_above_party", 8)),
        "request_timeout_minutes": int(rest_doc.get("request_timeout_minutes", 60)),
        "in_room_dining": bool(rest_doc.get("in_room_dining", False)),
    }


def _needs_approval(rules: dict[str, Any], party_size: int) -> bool:
    return (not rules["auto_confirm"]) or (party_size > rules["approval_above_party"])


def _slot_datetimes(date_str: str, time_str: str, tz: tzinfo) -> tuple[datetime, datetime]:
    try:
        d = date.fromisoformat(date_str.strip())
        parts = time_str.strip().split(":")
        t = time(int(parts[0]), int(parts[1]))
    except (ValueError, IndexError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid date or time format. Expected YYYY-MM-DD and HH:MM.",
        ) from exc
    local_dt = datetime(d.year, d.month, d.day, t.hour, t.minute, tzinfo=tz)
    return local_dt, local_dt.astimezone(UTC)


def _normalize_restaurant_name(value: str) -> str:
    """Normalize restaurant names for case- and punctuation-insensitive matching."""
    cleaned = re.sub(r"[^a-z0-9\s]", "", str(value or "").lower())
    return " ".join(cleaned.split())


async def _resolve_restaurant_candidates(db: TenantDatabase, query: str) -> list[dict[str, Any]]:
    "Resolve matching restaurant documents by id, slug, exact normalized name, or partial match."
    q = query.strip()
    if not q:
        return []
    try:
        oid = parse_object_id(q)
        doc = await db["restaurants"].find_one({"_id": oid})
        if doc:
            return [doc]
    except HTTPException:
        pass
    doc = await db["restaurants"].find_one({"slug": q.lower()})
    if doc:
        return [doc]
    q_norm = _normalize_restaurant_name(q)
    if not q_norm:
        return []
    all_items = [item async for item in db["restaurants"].find({}).sort("name", 1)]
    for item in all_items:
        if _normalize_restaurant_name(str(item.get("name") or "")) == q_norm:
            return [item]
    q_words = set(q_norm.split())
    partial_matches: list[dict[str, Any]] = []
    for item in all_items:
        name_norm = _normalize_restaurant_name(str(item.get("name") or ""))
        if not name_norm:
            continue
        if (
            q_norm in name_norm
            or name_norm in q_norm
            or (q_words and q_words.issubset(set(name_norm.split())))
        ):
            partial_matches.append(item)
    return partial_matches


async def _resolve_restaurant(db: TenantDatabase, query: str) -> dict[str, Any] | None:
    """Resolve a single restaurant document unambiguously."""
    candidates = await _resolve_restaurant_candidates(db, query)
    if len(candidates) == 1:
        return candidates[0]
    return None


async def _release_slot_seats(
    db: TenantDatabase,
    *,
    restaurant_id: str,
    date_str: str,
    time_str: str,
    party_size: int,
    session: Any = None,
) -> None:
    slot = await db["slots"].find_one(
        {"restaurant_id": restaurant_id, "date": date_str, "time": time_str},
        session=session,
    )
    if not slot:
        return
    current_booked = int(slot.get("seats_booked") or 0)
    new_booked = max(0, current_booked - int(party_size))
    await db["slots"].update_one(
        {"_id": slot["_id"]},
        {"$set": {"seats_booked": new_booked}},
        session=session,
    )


async def expire_stale_table_requests(db: TenantDatabase) -> int:
    """Release seats for pending approval table requests whose timeout has elapsed."""
    now = datetime.now(UTC)
    cursor = db["table_bookings"].find({"status": "requested", "request_expires_at": {"$lte": now}})
    expired_count = 0
    async for doc in cursor:
        res = await db["table_bookings"].update_one(
            {"_id": doc["_id"], "status": "requested"},
            {
                "$set": {
                    "status": "cancelled",
                    "cancel_reason": "Approval request window expired",
                    "expired_request": True,
                    "cancelled_at": now,
                    "updated_at": now,
                }
            },
        )
        if res.modified_count:
            expired_count += 1
            await _release_slot_seats(
                db,
                restaurant_id=str(doc.get("restaurant_id") or ""),
                date_str=str(doc.get("date") or ""),
                time_str=str(doc.get("time") or ""),
                party_size=int(doc.get("party_size") or 1),
            )
            await record_audit_event(
                db,
                actor_id="system",
                actor_role="system",
                actor_type="system",
                action="table_booking.request_expired",
                task_id=str(doc["_id"]),
                status_before="requested",
                status_after="cancelled",
                note=(
                    "Table "
                    f"{doc.get('code')}"
                    " ("
                    f"{doc.get('restaurant_name')}"
                    ") "
                    f"{doc.get('date')}"
                    " "
                    f"{doc.get('time')}"
                    " expired"
                ),
            )
    return expired_count


def serialize_table_booking(doc: dict[str, Any], *, mask_contact: bool = True) -> dict[str, Any]:
    """Serialize a table_bookings document for manager or guest APIs."""
    email = str(doc.get("guest_email") or "")
    phone = str(doc.get("guest_phone") or "")
    return {
        "id": str(doc["_id"]),
        "code": doc.get("code", ""),
        "restaurant_id": doc.get("restaurant_id", ""),
        "restaurant_name": doc.get("restaurant_name", ""),
        "restaurant_slug": doc.get("restaurant_slug", ""),
        "date": doc.get("date", ""),
        "time": doc.get("time", ""),
        "slot_start": _utc_iso(doc.get("slot_start")),
        "party_size": int(doc.get("party_size") or 1),
        "guest_name": doc.get("guest_name", ""),
        "guest_email": mask_email(email) if (mask_contact and email) else email,
        "guest_phone": mask_phone(phone) if (mask_contact and phone) else phone,
        "notes": doc.get("notes", ""),
        "status": doc.get("status", "confirmed"),
        "source": doc.get("source", "web"),
        "reservation_id": doc.get("reservation_id"),
        "room_number": doc.get("room_number"),
        "guest_language": doc.get("guest_language", "en"),
        "approval_needed": bool(doc.get("approval_needed", False)),
        "request_expires_at": _utc_iso(doc.get("request_expires_at")),
        "cancel_cutoff_hours": int(doc.get("cancel_cutoff_hours", 2)),
        "decline_reason": doc.get("decline_reason"),
        "cancel_reason": doc.get("cancel_reason"),
        "expired_request": bool(doc.get("expired_request", False)),
        "created_at": _utc_iso(doc.get("created_at")),
        "updated_at": _utc_iso(doc.get("updated_at")),
    }


def _time_diff_minutes(t1: str, t2: str) -> int:
    try:
        h1, m1 = [int(x) for x in t1.split(":")]
        h2, m2 = [int(x) for x in t2.split(":")]
        return abs((h1 * 60 + m1) - (h2 * 60 + m2))
    except (ValueError, AttributeError):
        return 9999


async def search_tables(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    *,
    date_str: str,
    party_size: int,
    restaurant_query: str | None = None,
    time_str: str | None = None,
) -> dict[str, Any]:
    """Search available dining slots for a date and party size, returning real
    alternatives if full/closed.
    """
    await expire_stale_table_requests(db)
    try:
        target_date = date.fromisoformat(date_str.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid date. Expected YYYY-MM-DD.",
        ) from exc

    if party_size < 1 or party_size > 50:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Party size must be between 1 and 50.",
        )

    tz = _hotel_tz(hotel_doc)
    now_local = datetime.now(tz)
    if target_date < now_local.date():
        return {
            "date": target_date.isoformat(),
            "weekday": target_date.strftime("%A"),
            "party_size": party_size,
            "error": "Selected date is in the past.",
            "restaurants": [],
            "alternatives": {"nearby_times": [], "other_outlets": [], "in_room_dining": []},
        }

    all_restaurants = [r async for r in db["restaurants"].find({}).sort("name", 1)]
    if not all_restaurants:
        return {
            "date": target_date.isoformat(),
            "weekday": target_date.strftime("%A"),
            "party_size": party_size,
            "error": "No restaurants are configured for this hotel.",
            "restaurants": [],
            "alternatives": {"nearby_times": [], "other_outlets": [], "in_room_dining": []},
        }

    selected_restaurants = all_restaurants
    if restaurant_query and restaurant_query.strip():
        candidates = await _resolve_restaurant_candidates(db, restaurant_query.strip())
        if len(candidates) > 1:
            names = [str(c.get("name") or "") for c in candidates]
            return {
                "date": target_date.isoformat(),
                "weekday": target_date.strftime("%A"),
                "party_size": party_size,
                ("error"): (
                    "Multiple restaurants match '"
                    f"{restaurant_query}"
                    "': "
                    f"{', '.join(names)}"
                    ". Please ask which one."
                ),
                "restaurants": [],
                "alternatives": {
                    "nearby_times": [],
                    "other_outlets": names,
                    "in_room_dining": [
                        r.get("name") for r in all_restaurants if r.get("in_room_dining")
                    ],
                },
            }
        if not candidates:
            return {
                "date": target_date.isoformat(),
                "weekday": target_date.strftime("%A"),
                "party_size": party_size,
                "error": f"Restaurant '{restaurant_query}' not found.",
                "restaurants": [],
                "alternatives": {
                    "nearby_times": [],
                    "other_outlets": [r.get("name") for r in all_restaurants],
                    "in_room_dining": [
                        r.get("name") for r in all_restaurants if r.get("in_room_dining")
                    ],
                },
            }
        selected_restaurants = [candidates[0]]

    wk_key = WEEKDAY_KEYS[target_date.weekday()]
    results: list[dict[str, Any]] = []
    other_outlets: list[dict[str, Any]] = []
    nearby_times: list[dict[str, Any]] = []
    in_room_outlets = [r.get("name", "") for r in all_restaurants if r.get("in_room_dining")]

    async def _eval_restaurant(rest: dict[str, Any]) -> dict[str, Any]:
        rid = str(rest["_id"])
        rules = _restaurant_rules(rest)
        hours_map = rest.get("opening_hours") or {}
        day_hours = hours_map.get(wk_key) or {}
        is_closed = bool(day_hours.get("closed", False))
        too_large = party_size > rules["max_party_size"]
        approval_needed = _needs_approval(rules, party_size)
        conf_mode = "needs restaurant confirmation" if approval_needed else "confirmed instantly"

        available_slots: list[dict[str, Any]] = []
        requested_slot_issue: str | None = None
        if not is_closed and not too_large:
            cursor = (
                db["slots"]
                .find({"restaurant_id": rid, "date": target_date.isoformat()})
                .sort("time", 1)
            )
            min_allowed_dt = now_local + timedelta(hours=rules["min_lead_hours"])
            async for slot in cursor:
                t_val = str(slot.get("time") or "")
                try:
                    slot_local, _ = _slot_datetimes(target_date.isoformat(), t_val, tz)
                except HTTPException:
                    continue
                seats_total = int(slot.get("seats_total") or 0)
                seats_booked = int(slot.get("seats_booked") or 0)
                seats_left = max(0, seats_total - seats_booked)
                blocked = bool(slot.get("blocked", False))
                is_past_or_soon = slot_local < min_allowed_dt
                is_avail = (not blocked) and (not is_past_or_soon) and (seats_left >= party_size)

                if time_str and t_val == time_str.strip():
                    if blocked:
                        requested_slot_issue = "blocked"
                    elif slot_local < now_local:
                        requested_slot_issue = "in_the_past"
                    elif is_past_or_soon:
                        requested_slot_issue = (
                            f"requires at least {rules['min_lead_hours']}h advance notice"
                        )
                    elif seats_left < party_size:
                        requested_slot_issue = "full"

                if is_avail:
                    available_slots.append(
                        {
                            "time": t_val,
                            "seats_left": seats_left,
                            "seats_total": seats_total,
                            "approval_needed": approval_needed,
                            "confirmation_mode": conf_mode,
                        }
                    )

        reason = None
        if is_closed:
            reason = f"Closed on {target_date.strftime('%A')}"
        elif too_large:
            reason = f"Party size {party_size} exceeds maximum {rules['max_party_size']} guests"
        elif requested_slot_issue:
            reason = f"Requested time {time_str} is {requested_slot_issue}"

        return {
            "restaurant_id": rid,
            "name": rest.get("name", ""),
            "slug": rest.get("slug", ""),
            "cuisine": rest.get("cuisine", ""),
            "opening_hours": day_hours,
            "rules": rules,
            "closed": is_closed,
            "too_large": too_large,
            "reason": reason,
            "available_slots": available_slots,
        }

    for rest in selected_restaurants:
        item = await _eval_restaurant(rest)
        results.append(item)
        if time_str and item["available_slots"]:
            has_exact = any(s["time"] == time_str.strip() for s in item["available_slots"])
            if not has_exact:
                sorted_near = sorted(
                    item["available_slots"],
                    key=lambda s: _time_diff_minutes(s["time"], time_str.strip()),
                )[:4]
                for s in sorted_near:
                    nearby_times.append(
                        {
                            "restaurant_id": item["restaurant_id"],
                            "restaurant_name": item["name"],
                            "time": s["time"],
                            "seats_left": s["seats_left"],
                            "confirmation_mode": s["confirmation_mode"],
                        }
                    )

    if restaurant_query and len(all_restaurants) > 1:
        selected_ids = {r["restaurant_id"] for r in results}
        for rest in all_restaurants:
            if str(rest["_id"]) in selected_ids:
                continue
            other = await _eval_restaurant(rest)
            if other["available_slots"]:
                other_outlets.append(
                    {
                        "restaurant_id": other["restaurant_id"],
                        "restaurant_name": other["name"],
                        "cuisine": other["cuisine"],
                        "times": [s["time"] for s in other["available_slots"][:5]],
                    }
                )

    return {
        "date": target_date.isoformat(),
        "weekday": target_date.strftime("%A"),
        "party_size": party_size,
        "restaurants": results,
        "alternatives": {
            "nearby_times": nearby_times,
            "other_outlets": other_outlets,
            "in_room_dining": in_room_outlets,
        },
    }


async def propose_table(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    *,
    restaurant_query: str,
    date_str: str,
    time_str: str,
    party_size: int,
) -> dict[str, Any]:
    """Revalidate availability and build a read-only table booking proposal card."""
    search_res = await search_tables(
        db,
        hotel_doc,
        date_str=date_str,
        party_size=party_size,
        restaurant_query=restaurant_query,
        time_str=time_str,
    )
    if search_res.get("error"):
        return {
            "ok": False,
            "error": search_res["error"],
            "alternatives": search_res.get("alternatives", {}),
        }
    rest_list = search_res.get("restaurants") or []
    if not rest_list:
        return {
            "ok": False,
            "error": "Restaurant not found.",
            "alternatives": search_res.get("alternatives", {}),
        }
    rest = rest_list[0]
    if rest.get("closed") or rest.get("too_large"):
        return {
            "ok": False,
            "error": rest.get("reason") or "Unavailable",
            "alternatives": search_res.get("alternatives", {}),
        }

    exact = next(
        (s for s in rest.get("available_slots", []) if s["time"] == time_str.strip()), None
    )
    if not exact:
        return {
            "ok": False,
            "error": rest.get("reason") or f"No seats available at {time_str} on {date_str}.",
            "alternatives": search_res.get("alternatives", {}),
        }

    rules = rest["rules"]
    return {
        "ok": True,
        "card": {
            "type": "table_proposal",
            "restaurant_id": rest["restaurant_id"],
            "restaurant_name": rest["name"],
            "cuisine": rest["cuisine"],
            "date": search_res["date"],
            "weekday": search_res["weekday"],
            "time": exact["time"],
            "party_size": party_size,
            "seats_left": exact["seats_left"],
            "approval_needed": exact["approval_needed"],
            "confirmation_mode": exact["confirmation_mode"],
            "cancel_cutoff_hours": rules["cancel_cutoff_hours"],
            "min_lead_hours": rules["min_lead_hours"],
        },
    }


async def _dispatch_in_stay_table_message(
    db: TenantDatabase,
    *,
    guest_id: str,
    language: str,
    restaurant_name: str,
    date_str: str,
    time_str: str,
    party_size: int,
    code: str,
    status_val: str,
    decline_reason: str | None = None,
) -> None:
    lang = language if language in {"en", "ar", "hi", "ru"} else "en"
    if status_val == "confirmed":
        msgs = {
            ("en"): (
                "Your table at "
                f"{restaurant_name}"
                " for "
                f"{party_size}"
                " guests on "
                f"{date_str}"
                " at "
                f"{time_str}"
                " is confirmed (Code: "
                f"{code}"
                ")."
            ),
            ("ar"): (
                "تم تأكيد طاولتك في "
                f"{restaurant_name}"
                " لـ "
                f"{party_size}"
                " ضيوف بتاريخ "
                f"{date_str}"
                " الساعة "
                f"{time_str}"
                " (الرمز: "
                f"{code}"
                ")."
            ),
            ("hi"): (
                f"{restaurant_name}"
                " में "
                f"{date_str}"
                " को "
                f"{time_str}"
                " बजे "
                f"{party_size}"
                " मेहमानों के लिए आपकी टेबल कन्फर्म हो गई है (कोड: "
                f"{code}"
                ")।"
            ),
            ("ru"): (
                "Ваш столик в "
                f"{restaurant_name}"
                " на "
                f"{party_size}"
                " гостей "
                f"{date_str}"
                " в "
                f"{time_str}"
                " подтверждён (код: "
                f"{code}"
                ")."
            ),
        }
    elif status_val == "requested":
        msgs = {
            ("en"): (
                "Your table request at "
                f"{restaurant_name}"
                " for "
                f"{party_size}"
                " guests on "
                f"{date_str}"
                " at "
                f"{time_str}"
                " has been received (Code: "
                f"{code}"
                "). The restaurant will confirm shortly."
            ),
            ("ar"): (
                "تم استلام طلب طاولتك في "
                f"{restaurant_name}"
                " لـ "
                f"{party_size}"
                " ضيوف بتاريخ "
                f"{date_str}"
                " الساعة "
                f"{time_str}"
                " (الرمز: "
                f"{code}"
                "). سيؤكد المطعم قريباً."
            ),
            ("hi"): (
                f"{restaurant_name}"
                " में "
                f"{date_str}"
                " को "
                f"{time_str}"
                " बजे "
                f"{party_size}"
                " मेहमानों के लिए आपका टेबल अनुरोध प्राप्त हो गया है (कोड: "
                f"{code}"
                ")। रेस्तरां जल्द ही कन्फर्म करेगा।"
            ),
            ("ru"): (
                "Ваш запрос на столик в "
                f"{restaurant_name}"
                " на "
                f"{party_size}"
                " гостей "
                f"{date_str}"
                " в "
                f"{time_str}"
                " получен (код: "
                f"{code}"
                "). Ресторан скоро подтвердит."
            ),
        }
    elif status_val == "declined":
        reason_part = f" Reason: {decline_reason}" if decline_reason else ""
        msgs = {
            ("en"): (
                "Your table request at "
                f"{restaurant_name}"
                " ("
                f"{code}"
                ") for "
                f"{date_str}"
                " at "
                f"{time_str}"
                " was declined."
                f"{reason_part}"
            ),
            ("ar"): (
                "تم رفض طلب طاولتك في "
                f"{restaurant_name}"
                " ("
                f"{code}"
                ") بتاريخ "
                f"{date_str}"
                " الساعة "
                f"{time_str}"
                "."
                f"{reason_part}"
            ),
            ("hi"): (
                f"{restaurant_name}"
                " ("
                f"{code}"
                ") में "
                f"{date_str}"
                " को "
                f"{time_str}"
                " बजे आपका टेबल अनुरोध अस्वीकार कर दिया गया।"
                f"{reason_part}"
            ),
            ("ru"): (
                "Ваш запрос на столик в "
                f"{restaurant_name}"
                " ("
                f"{code}"
                ") на "
                f"{date_str}"
                " в "
                f"{time_str}"
                " был отклонён."
                f"{reason_part}"
            ),
        }
    else:
        msgs = {
            ("en"): (
                "Your table booking at "
                f"{restaurant_name}"
                " ("
                f"{code}"
                ") for "
                f"{date_str}"
                " at "
                f"{time_str}"
                " has been cancelled."
            ),
            ("ar"): (
                "تم إلغاء حجز طاولتك في "
                f"{restaurant_name}"
                " ("
                f"{code}"
                ") بتاريخ "
                f"{date_str}"
                " الساعة "
                f"{time_str}"
                "."
            ),
            ("hi"): (
                f"{restaurant_name}"
                " ("
                f"{code}"
                ") में "
                f"{date_str}"
                " को "
                f"{time_str}"
                " बजे आपकी टेबल बुकिंग रद्द कर दी गई है।"
            ),
            ("ru"): (
                "Ваше бронирование столика в "
                f"{restaurant_name}"
                " ("
                f"{code}"
                ") на "
                f"{date_str}"
                " в "
                f"{time_str}"
                " отменено."
            ),
        }

    await db["chat_messages"].insert_one(
        {
            "guest_id": guest_id,
            "role": "assistant",
            "content": msgs[lang],
            "table_booking_code": code,
            "created_at": datetime.now(UTC),
        }
    )


async def create_table_booking(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    *,
    restaurant_id: str,
    date_str: str,
    time_str: str,
    party_size: int,
    guest_name: str,
    guest_email: str = "",
    guest_phone: str = "",
    notes: str = "",
    source: str = "web",
    session_id: str | None = None,
    reservation_id: str | None = None,
    guest_id: str | None = None,
    room_number: str | None = None,
    language: str = "en",
    ip_address: str | None = None,
    actor: str = "guest",
    bypass_lead_time: bool = False,
) -> dict[str, Any]:
    """Atomically reserve seats in a slot and create a table_bookings record."""
    await expire_stale_table_requests(db)

    if source in {"web", "concierge"}:
        if ip_address:
            check_rate_limit(f"tbl_ip:{ip_address}", limit=10, window_seconds=3600)
        if guest_email:
            check_rate_limit(
                f"tbl_email:{guest_email.strip().lower()}", limit=5, window_seconds=3600
            )

    rest = await _resolve_restaurant(db, restaurant_id)
    if not rest:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found.")

    rid = str(rest["_id"])
    rules = _restaurant_rules(rest)
    if not bypass_lead_time and party_size > rules["max_party_size"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Party size exceeds maximum of {rules['max_party_size']} guests.",
        )

    tz = _hotel_tz(hotel_doc)
    now_local = datetime.now(tz)
    slot_local, slot_utc = _slot_datetimes(date_str, time_str, tz)
    if not bypass_lead_time:
        if slot_local < now_local:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot book a time in the past."
            )
        if slot_local < now_local + timedelta(hours=rules["min_lead_hours"]):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Bookings require at least {rules['min_lead_hours']} hours advance notice.",
            )

    # Check weekday closed
    wk_key = WEEKDAY_KEYS[slot_local.weekday()]
    day_hours = (rest.get("opening_hours") or {}).get(wk_key) or {}
    if day_hours.get("closed"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Restaurant is closed on that day."
        )

    # One active booking per guest per 2-hour time window
    if source not in {"manager", "phone", "walk_in"}:
        win_start = slot_utc - timedelta(hours=2)
        win_end = slot_utc + timedelta(hours=2)
        dup_filter: dict[str, Any] = {
            "status": {"$in": list(ACTIVE_TABLE_STATUSES)},
            "slot_start": {"$gte": win_start, "$lte": win_end},
        }
        if reservation_id:
            dup_filter["reservation_id"] = reservation_id
        elif guest_email:
            dup_filter["guest_email"] = guest_email.strip().lower()
        else:
            dup_filter["guest_name"] = guest_name.strip()
        existing_dup = await db["table_bookings"].find_one(dup_filter)
        if existing_dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "You already have an active table booking ("
                    f"{existing_dup.get('code')}"
                    ") near this time."
                ),
            )

    approval_needed = (
        False if source in {"manager", "phone", "walk_in"} else _needs_approval(rules, party_size)
    )
    booking_status = "requested" if approval_needed else "confirmed"
    now_utc = datetime.now(UTC)
    request_expires_at = (
        now_utc + timedelta(minutes=rules["request_timeout_minutes"])
        if booking_status == "requested"
        else None
    )

    code = _generate_table_code()
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)

    doc = {
        "code": code,
        "restaurant_id": rid,
        "restaurant_name": rest.get("name", ""),
        "restaurant_slug": rest.get("slug", ""),
        "date": date_str.strip(),
        "time": time_str.strip(),
        "slot_start": slot_utc,
        "party_size": int(party_size),
        "guest_name": guest_name.strip(),
        "guest_email": guest_email.strip().lower(),
        "guest_phone": guest_phone.strip(),
        "notes": notes.strip(),
        "status": booking_status,
        "source": source,
        "session_id": session_id,
        "reservation_id": reservation_id,
        "guest_id": guest_id,
        "room_number": room_number,
        "guest_language": language if language in {"en", "ar", "hi", "ru"} else "en",
        "approval_needed": approval_needed,
        "request_expires_at": request_expires_at,
        "cancel_cutoff_hours": rules["cancel_cutoff_hours"],
        "token_hash": token_hash,
        "created_at": now_utc,
        "updated_at": now_utc,
    }

    client = (
        db._col_raw.database.client if hasattr(db, "_col_raw") else db["slots"]._col.database.client
    )

    async def _run_reserve_tx(session: Any = None) -> None:
        updated_slot = await db["slots"].find_one_and_update(
            {
                "restaurant_id": rid,
                "date": date_str.strip(),
                "time": time_str.strip(),
                "blocked": False,
                "$expr": {"$lte": [{"$add": ["$seats_booked", int(party_size)]}, "$seats_total"]},
            },
            {"$inc": {"seats_booked": int(party_size)}},
            session=session,
            return_document=ReturnDocument.AFTER,
        )
        if not updated_slot:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Selected time slot is full, blocked, or unavailable.",
            )
        res = await db["table_bookings"].insert_one(doc, session=session)
        doc["_id"] = res.inserted_id

    try:
        async with client.start_session() as session:
            async with await session.start_transaction():
                await _run_reserve_tx(session=session)
    except OperationFailure as exc:
        if "Transaction" in str(exc) or exc.code in {20, 263}:
            await _run_reserve_tx(session=None)
        else:
            raise

    await record_audit_event(
        db,
        actor_id=actor,
        actor_role="guest" if actor == "guest" else "manager",
        actor_type="user",
        action="table_booking.created",
        task_id=str(doc["_id"]),
        status_before=None,
        status_after=booking_status,
        note=(
            "Table "
            f"{code}"
            " at "
            f"{rest.get('name')}"
            " ("
            f"{date_str.strip()}"
            " "
            f"{time_str.strip()}"
            ", party "
            f"{party_size}"
            ", source "
            f"{source}"
            ")"
        )
        + (f" for {mask_email(guest_email)}" if guest_email else ""),
    )

    if source == "in_stay" and guest_id:
        await _dispatch_in_stay_table_message(
            db,
            guest_id=guest_id,
            language=doc["guest_language"],
            restaurant_name=rest.get("name", ""),
            date_str=date_str.strip(),
            time_str=time_str.strip(),
            party_size=party_size,
            code=code,
            status_val=booking_status,
        )
        if notes.strip():
            await create_task_record(
                db,
                room_number=room_number or "In-Stay",
                guest_id=guest_id,
                guest_name=guest_name.strip(),
                department="fnb",
                description=(
                    "Special request for table "
                    f"{code}"
                    " at "
                    f"{rest.get('name', '')}"
                    " ("
                    f"{date_str}"
                    " "
                    f"{time_str}"
                    "): "
                    f"{notes.strip()}"
                ),
                priority="normal",
                language=doc["guest_language"],
                source_message=notes.strip(),
                actor="system",
            )
    elif source in {"web", "concierge"} and guest_email.strip():
        from app.email_service import queue_table_booking_email

        base_url = get_settings().app_base_url.strip().rstrip("/") or "http://localhost:5173"
        manage_url = f"{base_url}/t/{raw_token}"
        email_type = "table_requested" if booking_status == "requested" else "table_confirmed"
        await queue_table_booking_email(
            db,
            table_booking=doc,
            hotel_doc=hotel_doc,
            email_type=email_type,
            manage_url=manage_url,
        )

    out = serialize_table_booking(doc, mask_contact=False)
    if source in {"web", "concierge"}:
        out["token"] = raw_token
        base_url = get_settings().app_base_url.strip().rstrip("/") or "http://localhost:5173"
        out["manage_url"] = f"{base_url}/t/{raw_token}"
    return out


async def _find_table_booking_by_token(
    raw_db: AsyncDatabase, raw_token: str
) -> tuple[TenantDatabase, dict[str, Any], dict[str, Any]]:
    token_hash = _hash_token(raw_token.strip())
    doc = await raw_db["table_bookings"].find_one({"token_hash": token_hash})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Table booking not found."
        )
    hid = str(doc["hotel_id"])
    hotel_doc = await raw_db["hotels"].find_one({"_id": parse_object_id(hid), "status": "active"})
    if not hotel_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Table booking not found."
        )
    from app.platform import resolve_hotel_modules

    if not resolve_hotel_modules(hotel_doc)["tables"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Table booking not found."
        )
    tdb = tenant_db(raw_db, hid)
    await expire_stale_table_requests(tdb)
    fresh = await tdb["table_bookings"].find_one({"_id": doc["_id"]})
    if not fresh:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Table booking not found."
        )
    return tdb, hotel_doc, fresh


async def get_public_table_booking(raw_db: AsyncDatabase, raw_token: str) -> dict[str, Any]:
    """Return guest-facing table booking details for /t/:token."""
    _, hotel_doc, doc = await _find_table_booking_by_token(raw_db, raw_token)
    slot_start = doc.get("slot_start")
    if isinstance(slot_start, datetime) and slot_start.tzinfo is None:
        slot_start = slot_start.replace(tzinfo=UTC)
    cutoff_hours = int(doc.get("cancel_cutoff_hours", 2))
    can_cancel = False
    if doc.get("status") in {"requested", "confirmed"} and isinstance(slot_start, datetime):
        can_cancel = datetime.now(UTC) <= (slot_start - timedelta(hours=cutoff_hours))

    data = serialize_table_booking(doc, mask_contact=False)
    data["can_cancel"] = can_cancel
    data["hotel"] = {
        "name": hotel_doc.get("name", ""),
        "slug": hotel_doc.get("slug", ""),
        "address": hotel_doc.get("address", ""),
        "phone": hotel_doc.get("phone", ""),
        "timezone": hotel_doc.get("timezone", "Asia/Dubai"),
    }
    return data


async def cancel_public_table_booking(
    raw_db: AsyncDatabase, raw_token: str, reason: str = ""
) -> dict[str, Any]:
    """Cancel a public table booking if within the cancellation cutoff."""
    tdb, hotel_doc, doc = await _find_table_booking_by_token(raw_db, raw_token)
    if doc.get("status") == "cancelled":
        return await get_public_table_booking(raw_db, raw_token)
    if doc.get("status") not in {"requested", "confirmed"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot cancel a booking with status '{doc.get('status')}'.",
        )
    slot_start = doc.get("slot_start")
    if isinstance(slot_start, datetime) and slot_start.tzinfo is None:
        slot_start = slot_start.replace(tzinfo=UTC)
    cutoff_hours = int(doc.get("cancel_cutoff_hours", 2))
    if isinstance(slot_start, datetime) and datetime.now(UTC) > (
        slot_start - timedelta(hours=cutoff_hours)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Online cancellation closes "
                f"{cutoff_hours}"
                " hours before the reservation. Please contact the restaurant."
            ),
        )

    now = datetime.now(UTC)
    res = await tdb["table_bookings"].update_one(
        {"_id": doc["_id"], "status": {"$in": ["requested", "confirmed"]}},
        {
            "$set": {
                "status": "cancelled",
                "cancel_reason": reason.strip() or "Cancelled by guest",
                "cancelled_at": now,
                "updated_at": now,
            }
        },
    )
    if res.modified_count:
        await _release_slot_seats(
            tdb,
            restaurant_id=str(doc.get("restaurant_id") or ""),
            date_str=str(doc.get("date") or ""),
            time_str=str(doc.get("time") or ""),
            party_size=int(doc.get("party_size") or 1),
        )
        await record_audit_event(
            tdb,
            actor_id="guest",
            actor_role="guest",
            actor_type="user",
            action="table_booking.cancelled",
            task_id=str(doc["_id"]),
            status_before=str(doc.get("status") or "confirmed"),
            status_after="cancelled",
            note=f"Table {doc.get('code')} cancelled: {reason.strip() or 'Cancelled by guest'}",
        )
        if doc.get("guest_email"):
            from app.email_service import queue_table_booking_email

            base_url = get_settings().app_base_url.strip().rstrip("/") or "http://localhost:5173"
            await queue_table_booking_email(
                tdb,
                table_booking={
                    **doc,
                    "status": "cancelled",
                    "cancel_reason": reason.strip() or "Cancelled by guest",
                },
                hotel_doc=hotel_doc,
                email_type="table_cancelled",
                manage_url=f"{base_url}/t/{raw_token.strip()}",
            )
    return await get_public_table_booking(raw_db, raw_token)


async def list_manager_table_bookings(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    *,
    date_str: str | None = None,
    restaurant_id: str | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    """Return table bookings and per-restaurant slot timelines for the manager portal."""
    await expire_stale_table_requests(db)
    target_date = (
        date_str.strip()
        if date_str and date_str.strip()
        else _hotel_now(hotel_doc).date().isoformat()
    )
    filt: dict[str, Any] = {"date": target_date}
    if restaurant_id and restaurant_id.strip():
        filt["restaurant_id"] = restaurant_id.strip()
    if status_filter and status_filter.strip():
        filt["status"] = status_filter.strip()

    bookings = [
        serialize_table_booking(doc, mask_contact=True)
        async for doc in db["table_bookings"].find(filt).sort([("time", 1), ("created_at", -1)])
    ]

    rest_filt = (
        {"_id": parse_object_id(restaurant_id.strip())}
        if (restaurant_id and restaurant_id.strip())
        else {}
    )
    restaurants = [r async for r in db["restaurants"].find(rest_filt).sort("name", 1)]
    timelines: list[dict[str, Any]] = []
    for rest in restaurants:
        rid = str(rest["_id"])
        slots = [
            {
                "id": str(s["_id"]),
                "time": s.get("time", ""),
                "seats_total": int(s.get("seats_total") or 0),
                "seats_booked": int(s.get("seats_booked") or 0),
                "seats_left": max(
                    0, int(s.get("seats_total") or 0) - int(s.get("seats_booked") or 0)
                ),
                "blocked": bool(s.get("blocked", False)),
            }
            async for s in db["slots"]
            .find({"restaurant_id": rid, "date": target_date})
            .sort("time", 1)
        ]
        timelines.append(
            {
                "restaurant_id": rid,
                "restaurant_name": rest.get("name", ""),
                "cuisine": rest.get("cuisine", ""),
                "slots": slots,
            }
        )

    return {
        "date": target_date,
        "bookings": bookings,
        "timelines": timelines,
    }


async def manager_table_booking_action(
    db: TenantDatabase,
    hotel_doc: dict[str, Any],
    booking_id: str,
    action: str,
    *,
    reason: str = "",
    actor: str = "manager",
) -> dict[str, Any]:
    """Perform a manager lifecycle transition on a table booking."""
    await expire_stale_table_requests(db)
    oid = parse_object_id(booking_id)
    doc = await db["table_bookings"].find_one({"_id": oid})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Table booking not found."
        )

    cur_status = str(doc.get("status") or "")
    now = datetime.now(UTC)
    updates: dict[str, Any] = {"updated_at": now}
    release_seats = False
    notify_status: str | None = None

    if action == "confirm":
        if cur_status != "requested":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only requested bookings can be confirmed.",
            )
        updates["status"] = "confirmed"
        updates["request_expires_at"] = None
        notify_status = "confirmed"
    elif action == "decline":
        if cur_status != "requested":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only requested bookings can be declined.",
            )
        if len(reason.strip()) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="A decline reason is required."
            )
        updates["status"] = "declined"
        updates["decline_reason"] = reason.strip()
        release_seats = True
        notify_status = "declined"
    elif action == "seat":
        if cur_status != "confirmed":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only confirmed bookings can be seated.",
            )
        updates["status"] = "seated"
    elif action == "complete":
        if cur_status not in {"confirmed", "seated"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Booking must be confirmed or seated.",
            )
        updates["status"] = "completed"
    elif action == "no_show":
        if cur_status not in {"confirmed", "seated"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Booking must be confirmed or seated.",
            )
        updates["status"] = "no_show"
        release_seats = True
    elif action == "cancel":
        if cur_status not in {"requested", "confirmed", "seated"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Booking cannot be cancelled."
            )
        updates["status"] = "cancelled"
        updates["cancel_reason"] = reason.strip() or "Cancelled by restaurant"
        updates["cancelled_at"] = now
        release_seats = True
        notify_status = "cancelled"
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid action.")

    await db["table_bookings"].update_one({"_id": oid}, {"$set": updates})
    if release_seats:
        await _release_slot_seats(
            db,
            restaurant_id=str(doc.get("restaurant_id") or ""),
            date_str=str(doc.get("date") or ""),
            time_str=str(doc.get("time") or ""),
            party_size=int(doc.get("party_size") or 1),
        )

    await record_audit_event(
        db,
        actor_id=actor,
        actor_role="manager",
        actor_type="user",
        action=f"table_booking.{action}",
        task_id=str(oid),
        status_before=cur_status,
        status_after=str(updates.get("status") or cur_status),
        note=f"Table {doc.get('code')}" + (f": {reason.strip()}" if reason.strip() else ""),
    )

    updated = await db["table_bookings"].find_one({"_id": oid})
    if notify_status and updated:
        if updated.get("source") == "in_stay" and updated.get("guest_id"):
            await _dispatch_in_stay_table_message(
                db,
                guest_id=str(updated["guest_id"]),
                language=str(updated.get("guest_language") or "en"),
                restaurant_name=str(updated.get("restaurant_name") or ""),
                date_str=str(updated.get("date") or ""),
                time_str=str(updated.get("time") or ""),
                party_size=int(updated.get("party_size") or 1),
                code=str(updated.get("code") or ""),
                status_val=notify_status,
                decline_reason=updated.get("decline_reason"),
            )
        elif updated.get("guest_email"):
            from app.email_service import queue_table_booking_email

            email_map = {
                "confirmed": "table_confirmed",
                "declined": "table_declined",
                "cancelled": "table_cancelled",
            }
            await queue_table_booking_email(
                db,
                table_booking=updated,
                hotel_doc=hotel_doc,
                email_type=email_map[notify_status],
                manage_url=None,
            )

    return serialize_table_booking(updated or doc, mask_contact=True)


async def manager_move_table_booking(
    db: TenantDatabase,
    booking_id: str,
    *,
    new_date: str,
    new_time: str,
    new_restaurant_id: str | None = None,
    actor: str = "manager",
) -> dict[str, Any]:
    """Move a table booking to another slot if seats allow."""
    oid = parse_object_id(booking_id)
    doc = await db["table_bookings"].find_one({"_id": oid})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Table booking not found."
        )
    if doc.get("status") not in ACTIVE_TABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Only active bookings can be moved."
        )

    target_rid = (
        new_restaurant_id.strip()
        if new_restaurant_id and new_restaurant_id.strip()
        else str(doc["restaurant_id"])
    )
    rest = await _resolve_restaurant(db, target_rid)
    if not rest:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Target restaurant not found."
        )

    party_size = int(doc.get("party_size") or 1)
    updated_slot = await db["slots"].find_one_and_update(
        {
            "restaurant_id": str(rest["_id"]),
            "date": new_date.strip(),
            "time": new_time.strip(),
            "blocked": False,
            "$expr": {"$lte": [{"$add": ["$seats_booked", party_size]}, "$seats_total"]},
        },
        {"$inc": {"seats_booked": party_size}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated_slot:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Target slot does not have enough available seats.",
        )

    await _release_slot_seats(
        db,
        restaurant_id=str(doc.get("restaurant_id") or ""),
        date_str=str(doc.get("date") or ""),
        time_str=str(doc.get("time") or ""),
        party_size=party_size,
    )

    now = datetime.now(UTC)
    await db["table_bookings"].update_one(
        {"_id": oid},
        {
            "$set": {
                "restaurant_id": str(rest["_id"]),
                "restaurant_name": rest.get("name", ""),
                "restaurant_slug": rest.get("slug", ""),
                "date": new_date.strip(),
                "time": new_time.strip(),
                "updated_at": now,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=actor,
        actor_role="manager",
        actor_type="user",
        action="table_booking.moved",
        task_id=str(oid),
        status_before=str(doc.get("status") or "confirmed"),
        status_after=str(doc.get("status") or "confirmed"),
        note=(
            "Table "
            f"{doc.get('code')}"
            " moved from "
            f"{doc.get('date')}"
            " "
            f"{doc.get('time')}"
            " to "
            f"{new_date.strip()}"
            " "
            f"{new_time.strip()}"
        ),
    )
    fresh = await db["table_bookings"].find_one({"_id": oid})
    return serialize_table_booking(fresh or doc, mask_contact=True)


async def get_covers_today_kpi(db: TenantDatabase, hotel_doc: dict[str, Any] | None) -> int:
    """Return total restaurant covers booked for today (confirmed/seated/completed)."""
    today_str = _hotel_now(hotel_doc).date().isoformat()
    total = 0
    cursor = db["table_bookings"].find(
        {"date": today_str, "status": {"$in": list(COVER_KPI_STATUSES)}},
        {"party_size": 1},
    )
    async for doc in cursor:
        total += int(doc.get("party_size") or 0)
    return total
