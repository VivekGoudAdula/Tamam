"""Platform-level MongoDB access for hotels, usage, platform_audit, indexes, and login lookups."""

import re
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.asynchronous.database import AsyncDatabase

DEFAULT_HOTEL_SLUG = "al-noor-grand-dubai"
DEFAULT_HOTEL_NAME = "Al Noor Grand Dubai"

DEFAULT_HOTEL_MODULES: dict[str, bool] = {
    "core": True,
    "booking": False,
    "tables": False,
    "feedback": False,
    "leads_concierge": False,
    "voice": False,
}


def resolve_hotel_modules(doc: dict[str, Any] | None) -> dict[str, bool]:
    """Return normalized per-hotel module flags with core always enabled."""
    raw = (doc or {}).get("modules")
    if not isinstance(raw, dict):
        return dict(DEFAULT_HOTEL_MODULES)
    return {
        "core": True,
        "booking": bool(raw.get("booking", False)),
        "tables": bool(raw.get("tables", False)),
        "feedback": bool(raw.get("feedback", False)),
        "leads_concierge": bool(raw.get("leads_concierge", False)),
        "voice": bool(raw.get("voice", False)),
    }


def serialize_hotel(doc: dict[str, Any]) -> dict[str, Any]:
    """Serialize a hotel document into a JSON-safe dict."""
    created_at = doc.get("created_at")
    return {
        "id": str(doc["_id"]),
        "name": doc["name"],
        "slug": doc["slug"],
        "city": doc.get("city", "Dubai"),
        "country": doc.get("country", "UAE"),
        "timezone": doc.get("timezone", "Asia/Dubai"),
        "currency": doc.get("currency", "AED"),
        "languages": doc.get("languages", ["en", "ar", "hi", "ru"]),
        "status": doc.get("status", "active"),
        "modules": resolve_hotel_modules(doc),
        "created_at": created_at.isoformat() if isinstance(created_at, datetime) else None,
    }


async def _drop_index_if_exists(collection: Any, index_name: str) -> None:
    """Drop an index by name if it exists on the collection."""
    info = await collection.index_information()
    if index_name in info:
        await collection.drop_index(index_name)


async def ensure_all_indexes(db: AsyncDatabase) -> None:
    """Create platform and compound tenant-scoped indexes."""
    # Drop legacy single-hotel unique indexes so multiple hotels can share room numbers, slugs, etc.
    await _drop_index_if_exists(db["rooms"], "number_1")
    await _drop_index_if_exists(db["guests"], "email_1")
    await _drop_index_if_exists(db["staff"], "email_1")
    await _drop_index_if_exists(db["restaurants"], "slug_1")
    await _drop_index_if_exists(db["inventory"], "item_1")
    await _drop_index_if_exists(db["inventory"], "sku_1")
    await _drop_index_if_exists(db["inventory"], "hotel_id_1_item_1")
    await _drop_index_if_exists(db["reservations"], "booking_code_1")

    # Replace sparse compound indexes with partialFilterExpression so null/missing keys don't
    # collide per hotel.
    res_indexes = await db["reservations"].index_information()
    if (
        "hotel_id_1_booking_code_1" in res_indexes
        and "partialFilterExpression" not in res_indexes["hotel_id_1_booking_code_1"]
    ):
        await db["reservations"].drop_index("hotel_id_1_booking_code_1")
    for col_name in ("settings", "sandbox_meta"):
        col_indexes = await db[col_name].index_information()
        if (
            "hotel_id_1_key_1" in col_indexes
            and "partialFilterExpression" not in col_indexes["hotel_id_1_key_1"]
        ):
            await db[col_name].drop_index("hotel_id_1_key_1")

    # Platform collections
    await db["hotels"].create_index("slug", unique=True)
    await db["platform_audit"].create_index([("timestamp", -1)])
    await db["usage"].create_index([("hotel_id", 1), ("date", 1)], unique=True)

    # Tenant-scoped collections (compound indexes start with hotel_id)
    await db["users"].create_index("email", unique=True)
    await db["users"].create_index([("hotel_id", 1), ("role", 1)])
    await db["rooms"].create_index([("hotel_id", 1), ("number", 1)], unique=True)
    await db["room_types"].create_index([("hotel_id", 1), ("name", 1)], unique=True)
    await db["hotel_info"].create_index([("hotel_id", 1), ("language", 1)])
    await db["guests"].create_index([("hotel_id", 1), ("email", 1)], unique=True)
    await db["staff"].create_index([("hotel_id", 1), ("email", 1)], unique=True)
    await db["staff"].create_index([("hotel_id", 1), ("department", 1)])
    await db["reservations"].create_index(
        [("hotel_id", 1), ("booking_code", 1)],
        unique=True,
        partialFilterExpression={"booking_code": {"$type": "string"}},
    )
    await db["reservations"].create_index([("hotel_id", 1), ("status", 1)])
    await db["shifts"].create_index([("hotel_id", 1), ("date", 1), ("shift", 1), ("department", 1)])
    await db["restaurants"].create_index([("hotel_id", 1), ("slug", 1)], unique=True)
    await db["slots"].create_index([("hotel_id", 1), ("restaurant_slug", 1), ("date", 1)])
    await db["inventory"].create_index([("hotel_id", 1), ("sku", 1)], unique=True)
    await db["tasks"].create_index([("hotel_id", 1), ("status", 1), ("department", 1)])
    await db["tasks"].create_index([("hotel_id", 1), ("assigned_to", 1), ("status", 1)])
    await db["tasks"].create_index([("hotel_id", 1), ("guest_id", 1)])
    await db["audit_events"].create_index([("hotel_id", 1), ("task_id", 1), ("timestamp", -1)])
    await db["audit_events"].create_index([("hotel_id", 1), ("action", 1), ("timestamp", -1)])
    await db["chat_messages"].create_index([("hotel_id", 1), ("guest_id", 1), ("created_at", 1)])
    await db["agent_runs"].create_index([("hotel_id", 1), ("created_at", -1)])
    await db["agent_runs"].create_index([("hotel_id", 1), ("guest_id", 1)])
    await db["approvals"].create_index([("hotel_id", 1), ("status", 1), ("created_at", -1)])
    await db["security_events"].create_index([("hotel_id", 1), ("created_at", -1)])
    await db["alerts"].create_index([("hotel_id", 1), ("acknowledged", 1), ("created_at", -1)])
    await db["translations"].create_index([("hotel_id", 1), ("task_id", 1), ("created_at", -1)])
    await db["settings"].create_index(
        [("hotel_id", 1), ("key", 1)],
        unique=True,
        partialFilterExpression={"key": {"$type": "string"}},
    )
    await db["payments"].create_index([("hotel_id", 1), ("booking_id", 1)])
    await db["payments"].create_index("link_id", unique=True)
    await db["payments"].create_index([("hotel_id", 1), ("created_at", -1)])
    await db["email_events"].create_index([("hotel_id", 1), ("booking_id", 1), ("created_at", -1)])
    await db["bookings"].create_index("manage_token_hash")
    # A competing insert must conflict even when both readers saw the last room free.
    await db["bookings"].create_index(
        [("hotel_id", 1), ("room_number", 1), ("hold_dates", 1)],
        unique=True,
        partialFilterExpression={"status": "held", "hold_dates": {"$exists": True}},
    )
    await db["table_bookings"].create_index([("hotel_id", 1), ("code", 1)], unique=True)
    await db["table_bookings"].create_index(
        [("hotel_id", 1), ("restaurant_id", 1), ("date", 1), ("time", 1)]
    )
    await db["table_bookings"].create_index(
        [("hotel_id", 1), ("status", 1), ("request_expires_at", 1)]
    )
    await db["table_bookings"].create_index(
        [("hotel_id", 1), ("session_id", 1), ("created_at", -1)]
    )
    await db["table_bookings"].create_index(
        "token_hash",
        unique=True,
        partialFilterExpression={"token_hash": {"$type": "string"}},
    )
    await db["feedback_requests"].create_index(
        [("hotel_id", 1), ("reservation_id", 1)], unique=True
    )
    await db["feedback_requests"].create_index([("hotel_id", 1), ("status", 1), ("created_at", -1)])
    await db["feedback_requests"].create_index(
        "token_hash",
        unique=True,
        partialFilterExpression={"token_hash": {"$type": "string"}},
    )
    await db["public_leads"].create_index([("hotel_id", 1), ("created_at", -1)])
    await db["public_leads"].create_index([("hotel_id", 1), ("status", 1)])
    await db["public_photos"].create_index([("hotel_id", 1), ("order", 1)])
    await db["concierge_sessions"].create_index([("hotel_id", 1), ("session_id", 1)], unique=True)
    await db["concierge_sessions"].create_index("updated_at", expireAfterSeconds=7 * 24 * 3600)
    await db["concierge_messages"].create_index(
        [("hotel_id", 1), ("session_id", 1), ("created_at", 1)]
    )
    await db["concierge_messages"].create_index("created_at", expireAfterSeconds=7 * 24 * 3600)
    await db["bookings"].create_index([("hotel_id", 1), ("code", 1)], unique=True)
    await db["bookings"].create_index([("hotel_id", 1), ("status", 1), ("hold_expires_at", 1)])
    await db["bookings"].create_index(
        [("hotel_id", 1), ("room_number", 1), ("check_in", 1), ("check_out", 1)]
    )
    await db["bookings"].create_index(
        "token_hash",
        unique=True,
        partialFilterExpression={"token_hash": {"$type": "string"}},
    )
    await db["sandbox_meta"].create_index(
        [("hotel_id", 1), ("key", 1)],
        unique=True,
        partialFilterExpression={"key": {"$type": "string"}},
    )
    await db["eval_runs"].create_index([("hotel_id", 1), ("started_at", -1)])
    await db["staff_notifications"].create_index(
        [("hotel_id", 1), ("staff_id", 1), ("created_at", -1)]
    )


async def get_hotel_by_id(db: AsyncDatabase, hotel_id: str) -> dict[str, Any] | None:
    """Fetch a hotel document by ObjectId string."""
    try:
        oid = ObjectId(hotel_id)
    except InvalidId:
        return None
    return await db["hotels"].find_one({"_id": oid})


async def get_hotel_by_slug(db: AsyncDatabase, slug: str) -> dict[str, Any] | None:
    """Fetch a hotel document by slug."""
    return await db["hotels"].find_one({"slug": slug.strip().lower()})


async def get_default_demo_hotel(db: AsyncDatabase) -> dict[str, Any] | None:
    """Return the default demo hotel (al-noor-grand-dubai or first active hotel)."""
    doc = await db["hotels"].find_one({"slug": DEFAULT_HOTEL_SLUG, "status": "active"})
    if doc is None:
        doc = await db["hotels"].find_one({"status": "active"}, sort=[("created_at", 1)])
    return doc


async def list_active_hotels(db: AsyncDatabase) -> list[dict[str, Any]]:
    """Return all hotels with status == 'active'."""
    cursor = db["hotels"].find({"status": "active"}).sort("created_at", 1)
    return [doc async for doc in cursor]


async def record_usage(
    db: AsyncDatabase,
    hotel_id: str | None,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
) -> None:
    """Increment per-hotel daily LLM call and token usage counters."""
    if not hotel_id:
        return
    day_key = datetime.now(UTC).strftime("%Y-%m-%d")
    await db["usage"].update_one(
        {"hotel_id": hotel_id, "date": day_key},
        {
            "$inc": {
                "llm_calls": 1,
                "prompt_tokens": max(0, int(prompt_tokens)),
                "completion_tokens": max(0, int(completion_tokens)),
                "total_tokens": max(0, int(total_tokens)),
            },
            "$setOnInsert": {"hotel_id": hotel_id, "date": day_key},
        },
        upsert=True,
    )


async def record_platform_audit(
    db: AsyncDatabase,
    *,
    actor_id: str,
    actor_email: str,
    action: str,
    target_hotel_id: str | None = None,
    note: str | None = None,
) -> None:
    """Append an immutable super_admin action to platform_audit."""
    await db["platform_audit"].insert_one(
        {
            "timestamp": datetime.now(UTC),
            "actor_id": actor_id,
            "actor_email": actor_email,
            "action": action,
            "target_hotel_id": target_hotel_id,
            "note": note,
        }
    )


async def find_user_by_email(db: AsyncDatabase, email: str) -> dict[str, Any] | None:
    """Look up a user by email across platform/tenants for login."""
    return await db["users"].find_one({"email": email.strip().lower()})


async def find_user_by_id(db: AsyncDatabase, user_id: str) -> dict[str, Any] | None:
    """Look up a user by ObjectId string across platform/tenants for JWT validation."""
    try:
        oid = ObjectId(user_id)
    except InvalidId:
        return None
    return await db["users"].find_one({"_id": oid})


async def find_user_by_invite_token(db: AsyncDatabase, token: str) -> dict[str, Any] | None:
    """Look up an invited/resetting user by hashed single-use token."""
    from app.security import hash_invite_token

    clean = token.strip()
    if not clean:
        return None
    token_hash = hash_invite_token(clean)
    return await db["users"].find_one(
        {"$or": [{"invite_token_hash": token_hash}, {"invite_token": clean}]}
    )


def compute_user_invite_status(user_doc: dict[str, Any]) -> str:
    """Compute user lifecycle status: invited | active | deactivated | invite_expired."""
    raw_status = user_doc.get("status")
    if raw_status == "deactivated" or (user_doc.get("active") is False and raw_status != "invited"):
        return "deactivated"
    if raw_status == "invited" or not user_doc.get("password_hash"):
        expires_at = user_doc.get("invite_expires_at")
        if isinstance(expires_at, datetime):
            exp = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=UTC)
            if exp < datetime.now(UTC):
                return "invite_expired"
        return "invited"
    return "active"


async def update_user_by_id(
    db: AsyncDatabase, user_id: ObjectId, update_set: dict[str, Any]
) -> None:
    """Update a user document by _id (used for password/invite updates)."""
    await db["users"].update_one({"_id": user_id}, {"$set": update_set})


async def find_reservation_for_login(
    db: AsyncDatabase,
    *,
    reservation_id: str | None = None,
    booking_code: str | None = None,
    hotel_id: str | None = None,
) -> dict[str, Any] | None:
    "Look up a reservation for stay login (by _id or booking_code, optionally scoped to hotel_id)."
    if reservation_id:
        try:
            oid = ObjectId(reservation_id)
        except InvalidId:
            return None
        query: dict[str, Any] = {"_id": oid}
        if hotel_id:
            query["hotel_id"] = hotel_id
        return await db["reservations"].find_one(query)

    if booking_code:
        query = {"booking_code": booking_code.strip().upper()}
        if hotel_id:
            query["hotel_id"] = hotel_id
        return await db["reservations"].find_one(query)

    return None


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return round(ordered[low] + (ordered[high] - ordered[low]) * frac, 1)


async def list_all_hotels(db: AsyncDatabase) -> list[dict[str, Any]]:
    """Return all hotels sorted by created_at."""
    cursor = db["hotels"].find({}).sort("created_at", 1)
    return [serialize_hotel(doc) async for doc in cursor]


async def generate_unique_hotel_slug(db: AsyncDatabase, name: str) -> str:
    """Build a unique URL-safe slug from a hotel name."""
    base = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")[:64] or "hotel"
    candidate = base
    suffix = 2
    while await get_hotel_by_slug(db, candidate) is not None:
        candidate = f"{base[:56]}-{suffix}"
        suffix += 1
    return candidate


async def create_hotel_record(
    db: AsyncDatabase,
    *,
    name: str,
    slug: str,
    city: str,
    country: str,
    timezone: str,
    currency: str,
    languages: list[str],
) -> dict[str, Any]:
    """Insert a new hotel document and return its serialized representation."""
    now = datetime.now(UTC)
    doc = {
        "name": name.strip(),
        "slug": slug.strip().lower(),
        "city": city.strip(),
        "country": country.strip(),
        "timezone": timezone.strip(),
        "currency": currency.strip().upper(),
        "languages": languages,
        "status": "active",
        "created_at": now,
    }
    res = await db["hotels"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return serialize_hotel(doc)


async def update_hotel_record(
    db: AsyncDatabase, hotel_id: str, updates: dict[str, Any]
) -> dict[str, Any] | None:
    """Update a hotel document by ID and return serialized doc."""
    try:
        oid = ObjectId(hotel_id)
    except InvalidId:
        return None
    if updates:
        await db["hotels"].update_one({"_id": oid}, {"$set": updates})
    doc = await db["hotels"].find_one({"_id": oid})
    return serialize_hotel(doc) if doc else None


async def update_hotel_location_for_manager(
    hotel_id: str, updates: dict[str, Any]
) -> dict[str, Any] | None:
    """Update hotel timezone/city/country from the manager portal using the platform db."""
    from app.db import db_manager

    clean = {k: v.strip() for k, v in updates.items() if isinstance(v, str) and v.strip()}
    if not clean:
        hotel = await get_hotel_by_id(db_manager.get_database(), hotel_id)
        return serialize_hotel(hotel) if hotel else None
    return await update_hotel_record(db_manager.get_database(), hotel_id, clean)


async def compute_platform_overview(db: AsyncDatabase) -> dict[str, Any]:
    """Aggregate platform-wide metrics and per-hotel summary rows."""
    from datetime import timedelta

    now = datetime.now(UTC)
    thirty_days_ago = now - timedelta(days=30)
    month_prefix = now.strftime("%Y-%m-")

    hotels = await list_all_hotels(db)
    active_count = sum(1 for h in hotels if h["status"] == "active")
    suspended_count = sum(1 for h in hotels if h["status"] == "suspended")

    managers_total = await db["users"].count_documents({"role": "manager"})
    staff_total = await db["staff"].count_documents({})
    rooms_total = await db["rooms"].count_documents({})
    stays_total = await db["reservations"].count_documents(
        {"status": {"$in": ["upcoming", "arriving", "in_house", "departing"]}}
    )
    tasks_30d = await db["tasks"].count_documents({"created_at": {"$gte": thirty_days_ago}})
    agent_runs_30d = await db["agent_runs"].count_documents(
        {"created_at": {"$gte": thirty_days_ago}}
    )
    approvals_total = await db["approvals"].count_documents({})
    emergencies_total = await db["alerts"].count_documents({})

    usage_month_calls = 0
    usage_month_tokens = 0
    async for u in db["usage"].find({"date": {"$regex": f"^{month_prefix}"}}):
        usage_month_calls += int(u.get("llm_calls", 0))
        usage_month_tokens += int(u.get("total_tokens", 0))

    per_hotel: list[dict[str, Any]] = []
    for h in hotels:
        hid = h["id"]
        h_managers = await db["users"].count_documents({"hotel_id": hid, "role": "manager"})
        h_staff = await db["staff"].count_documents({"hotel_id": hid})
        h_rooms = await db["rooms"].count_documents({"hotel_id": hid})
        h_tasks_30d = await db["tasks"].count_documents(
            {"hotel_id": hid, "created_at": {"$gte": thirty_days_ago}}
        )
        ack_mins: list[float] = []
        async for t in db["tasks"].find(
            {
                "hotel_id": hid,
                "created_at": {"$gte": thirty_days_ago},
                "assigned_at": {"$ne": None},
                "acknowledged_at": {"$ne": None},
            },
            {"assigned_at": 1, "acknowledged_at": 1},
        ):
            a_at = t["assigned_at"]
            k_at = t["acknowledged_at"]
            a_utc = a_at.replace(tzinfo=UTC) if a_at.tzinfo is None else a_at
            k_utc = k_at.replace(tzinfo=UTC) if k_at.tzinfo is None else k_at
            ack_mins.append(max(0.0, (k_utc - a_utc).total_seconds() / 60.0))

        last_task = await db["tasks"].find_one(
            {"hotel_id": hid}, {"created_at": 1}, sort=[("created_at", -1)]
        )
        last_audit = await db["audit_events"].find_one(
            {"hotel_id": hid}, {"timestamp": 1}, sort=[("timestamp", -1)]
        )
        candidates = []
        if last_task and isinstance(last_task.get("created_at"), datetime):
            candidates.append(last_task["created_at"])
        if last_audit and isinstance(last_audit.get("timestamp"), datetime):
            candidates.append(last_audit["timestamp"])
        last_activity = max(candidates).isoformat() if candidates else h.get("created_at")

        per_hotel.append(
            {
                "id": hid,
                "name": h["name"],
                "slug": h["slug"],
                "city": h["city"],
                "status": h["status"],
                "managers": h_managers,
                "staff": h_staff,
                "rooms": h_rooms,
                "tasks_30d": h_tasks_30d,
                "median_ack_min": _percentile(ack_mins, 50),
                "last_activity": last_activity,
            }
        )

    return {
        "counts": {
            "hotels_active": active_count,
            "hotels_suspended": suspended_count,
            "managers": managers_total,
            "staff": staff_total,
            "rooms": rooms_total,
            "stays": stays_total,
            "tasks_30d": tasks_30d,
            "agent_runs_30d": agent_runs_30d,
            "approvals": approvals_total,
            "emergencies": emergencies_total,
            "llm_calls_month": usage_month_calls,
            "llm_tokens_month": usage_month_tokens,
        },
        "hotels": per_hotel,
    }


async def list_platform_usage(db: AsyncDatabase) -> dict[str, Any]:
    """Return LLM usage totals and per-hotel breakdown."""
    hotels = {h["id"]: h["name"] for h in await list_all_hotels(db)}
    by_hotel: dict[str, dict[str, Any]] = {}
    daily: list[dict[str, Any]] = []
    total_calls = 0
    total_tokens = 0

    async for u in db["usage"].find({}).sort("date", -1).limit(500):
        hid = str(u.get("hotel_id", ""))
        calls = int(u.get("llm_calls", 0))
        tokens = int(u.get("total_tokens", 0))
        prompt_t = int(u.get("prompt_tokens", 0))
        comp_t = int(u.get("completion_tokens", 0))
        total_calls += calls
        total_tokens += tokens

        if hid not in by_hotel:
            by_hotel[hid] = {
                "hotel_id": hid,
                "hotel_name": hotels.get(hid, hid),
                "llm_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            }
        by_hotel[hid]["llm_calls"] += calls
        by_hotel[hid]["prompt_tokens"] += prompt_t
        by_hotel[hid]["completion_tokens"] += comp_t
        by_hotel[hid]["total_tokens"] += tokens

        daily.append(
            {
                "hotel_id": hid,
                "hotel_name": hotels.get(hid, hid),
                "date": u.get("date"),
                "llm_calls": calls,
                "prompt_tokens": prompt_t,
                "completion_tokens": comp_t,
                "total_tokens": tokens,
            }
        )

    return {
        "total_calls": total_calls,
        "total_tokens": total_tokens,
        "by_hotel": list(by_hotel.values()),
        "daily": daily,
    }


async def list_platform_audit(
    db: AsyncDatabase, *, skip: int = 0, limit: int = 50
) -> dict[str, Any]:
    """Return paged platform_audit entries."""
    total = await db["platform_audit"].count_documents({})
    cursor = db["platform_audit"].find({}).sort("timestamp", -1).skip(skip).limit(limit)
    items: list[dict[str, Any]] = []
    async for doc in cursor:
        ts = doc.get("timestamp")
        items.append(
            {
                "id": str(doc["_id"]),
                "timestamp": ts.isoformat() if isinstance(ts, datetime) else None,
                "actor_id": doc.get("actor_id"),
                "actor_email": doc.get("actor_email"),
                "action": doc.get("action"),
                "target_hotel_id": doc.get("target_hotel_id"),
                "note": doc.get("note"),
            }
        )
    return {"total": total, "items": items}
