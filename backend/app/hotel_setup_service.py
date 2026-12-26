"""Tenant-scoped hotel setup service: profile, rooms, room types, restaurants, slots,
inventory, SLA, rules, info base, CSV import.
"""

import csv
import io
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from PIL import Image, ImageOps

from app.platform import get_hotel_by_id, serialize_hotel, update_hotel_record
from app.policy import RESTRICTED_ACTION_RULES
from app.task_service import parse_object_id, record_audit_event
from app.tenant import TenantDatabase

MAX_ROOM_PHOTOS = 4
MAX_PHOTO_BYTES = 200 * 1024
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
UAE_COUNTRIES = {"uae", "united arab emirates", "ae"}
UAE_EMERGENCY_DEFAULTS = {
    "ambulance": "998",
    "police": "999",
    "fire": "997",
    "security_desk": "",
}
EMPTY_EMERGENCY_DEFAULTS = {
    "ambulance": "",
    "police": "",
    "fire": "",
    "security_desk": "",
}

DEFAULT_DEPARTMENT_NAMES = (
    "housekeeping",
    "engineering",
    "front_desk",
    "dining",
    "concierge",
    "security",
)

DEFAULT_PRIORITY_SLA: dict[str, dict[str, int]] = {
    "low": {"acknowledge_minutes": 15, "complete_minutes": 90},
    "normal": {"acknowledge_minutes": 10, "complete_minutes": 45},
    "high": {"acknowledge_minutes": 5, "complete_minutes": 25},
    "urgent": {"acknowledge_minutes": 3, "complete_minutes": 15},
}


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-") or "item"


def _sku_from_name(name: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "-", name.strip().upper()).strip("-")[:24] or "ITEM"


def _default_opening_hours() -> dict[str, dict[str, Any]]:
    return {day: {"open": "07:00", "close": "23:00", "closed": False} for day in WEEKDAYS}


def _parse_hhmm(value: str) -> int:
    hh, mm = value.split(":")
    h, m = int(hh), int(mm)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError("Invalid time")
    return h * 60 + m


def _format_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _serialize(doc: dict[str, Any]) -> dict[str, Any]:
    out = dict(doc)
    if "_id" in out:
        out["id"] = str(out.pop("_id"))
    for k, v in list(out.items()):
        if isinstance(v, datetime):
            out[k] = v.isoformat()
    return out


# ── Checklist ────────────────────────────────────────────────────────────────


async def get_setup_checklist(db: TenantDatabase, hotel_id: str) -> dict[str, Any]:
    """Compute setup completion checklist for the manager's hotel."""
    profile = await get_hotel_profile(db, hotel_id)
    room_types_count = await db["room_types"].count_documents({})
    rooms_count = await db["rooms"].count_documents({"status": {"$ne": "inactive"}})
    restaurants_count = await db["restaurants"].count_documents({})
    inventory_count = await db["inventory"].count_documents({})
    staff_count = await db["users"].count_documents({"role": "staff", "active": {"$ne": False}})
    info_count = await db["hotel_info"].count_documents({})

    profile_done = bool(profile.get("name")) and bool(
        profile.get("address") or profile.get("phone")
    )
    items = [
        {
            "key": "profile",
            "label": "Hotel profile & emergency numbers",
            "done": profile_done,
            "count": 1 if profile_done else 0,
        },
        {
            "key": "room_types",
            "label": "Room types",
            "done": room_types_count > 0,
            "count": room_types_count,
        },
        {"key": "rooms", "label": "Rooms", "done": rooms_count > 0, "count": rooms_count},
        {
            "key": "restaurants",
            "label": "Restaurants & dining slots",
            "done": restaurants_count > 0,
            "count": restaurants_count,
        },
        {
            "key": "inventory",
            "label": "Inventory items",
            "done": inventory_count > 0,
            "count": inventory_count,
        },
        {"key": "staff", "label": "Team & staff", "done": staff_count > 0, "count": staff_count},
        {
            "key": "hotel_info",
            "label": "Hotel info base (FAQs)",
            "done": info_count > 0,
            "count": info_count,
        },
    ]
    completed = sum(1 for item in items if item["done"])
    return {"completed": completed, "total": len(items), "items": items}


# ── Profile & Emergency Numbers ──────────────────────────────────────────────


async def get_hotel_profile(db: TenantDatabase, hotel_id: str) -> dict[str, Any]:
    """Return merged hotel profile and emergency numbers for the tenant."""
    from app.db import db_manager

    hotel_doc = await get_hotel_by_id(db_manager.get_database(), hotel_id)
    hotel = serialize_hotel(hotel_doc) if hotel_doc else {}
    settings_doc = await db["settings"].find_one({"key": "hotel_profile"}) or {}

    country = str(hotel.get("country") or "").strip().lower()
    default_emergency = (
        dict(UAE_EMERGENCY_DEFAULTS) if country in UAE_COUNTRIES else dict(EMPTY_EMERGENCY_DEFAULTS)
    )
    stored_emergency = settings_doc.get("emergency_numbers")
    emergency = (
        {**default_emergency, **{k: str(v or "") for k, v in stored_emergency.items()}}
        if isinstance(stored_emergency, dict)
        else default_emergency
    )

    languages = hotel.get("languages") or ["en", "ar", "hi", "ru"]
    return {
        "name": hotel.get("name", ""),
        "slug": hotel.get("slug", ""),
        "city": hotel.get("city", ""),
        "country": hotel.get("country", ""),
        "timezone": hotel.get("timezone", "Asia/Dubai"),
        "address": settings_doc.get("address", ""),
        "phone": settings_doc.get("phone", ""),
        "check_in_time": settings_doc.get("check_in_time", "15:00"),
        "check_out_time": settings_doc.get("check_out_time", "12:00"),
        "currency": hotel.get("currency", "AED"),
        "languages": languages,
        "default_reply_language": settings_doc.get("default_reply_language")
        or (languages[0] if languages else "en"),
        "emergency_numbers": emergency,
    }


async def update_hotel_profile(
    db: TenantDatabase,
    hotel_id: str,
    payload: dict[str, Any],
    *,
    actor_id: str,
) -> dict[str, Any]:
    """Update hotel profile settings and platform hotel metadata; audit change."""
    from app.db import db_manager

    _parse_hhmm(payload["check_in_time"])
    _parse_hhmm(payload["check_out_time"])
    languages = [lang.strip().lower() for lang in payload["languages"] if lang.strip()]
    if not languages:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="At least one language is required"
        )

    default_lang = payload["default_reply_language"].strip().lower()
    if default_lang not in languages:
        languages.append(default_lang)

    await update_hotel_record(
        db_manager.get_database(),
        hotel_id,
        {
            "name": payload["name"].strip(),
            "currency": payload["currency"].strip().upper(),
            "languages": languages,
        },
    )
    await db["settings"].update_one(
        {"key": "hotel_profile"},
        {
            "$set": {
                "key": "hotel_profile",
                "address": payload.get("address", "").strip(),
                "phone": payload.get("phone", "").strip(),
                "check_in_time": payload["check_in_time"],
                "check_out_time": payload["check_out_time"],
                "default_reply_language": default_lang,
                "emergency_numbers": {
                    k: str(payload["emergency_numbers"].get(k, "")).strip()
                    for k in ("ambulance", "police", "fire", "security_desk")
                },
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
        action="hotel_setup.profile_updated",
        task_id=hotel_id,
        note=f"Updated hotel profile ({payload['name'].strip()})",
    )
    return await get_hotel_profile(db, hotel_id)


# ── Room Types & WebP GridFS Photos ──────────────────────────────────────────


def _resize_to_webp(raw_bytes: bytes) -> bytes:
    """Resize image to <=1200px width and encode as WebP <=200KB."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            if img.width > 1200:
                ratio = 1200 / float(img.width)
                img = img.resize((1200, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)
            for quality in (82, 70, 58, 45, 32):
                buf = io.BytesIO()
                img.save(buf, format="WEBP", quality=quality, method=6)
                data = buf.getvalue()
                if len(data) <= MAX_PHOTO_BYTES:
                    return data
            # Downscale further if still > 200KB
            img.thumbnail((800, 800), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="WEBP", quality=50, method=6)
            data = buf.getvalue()
            if len(data) <= MAX_PHOTO_BYTES:
                return data
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid image file: {exc}",
        ) from exc
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Image exceeds 200KB even after WebP compression",
    )


async def list_room_types(db: TenantDatabase) -> list[dict[str, Any]]:
    docs = await db["room_types"].find({}, sort=[("name", 1)]).to_list(length=200)
    return [_serialize(d) for d in docs]


async def create_room_type(
    db: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    name = payload["name"].strip()
    if await db["room_types"].find_one(
        {"name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Room type name already exists"
        )
    now = datetime.now(UTC)
    doc = {
        "name": name,
        "description": payload.get("description", "").strip(),
        "capacity": int(payload["capacity"]),
        "bed_type": payload["bed_type"].strip(),
        "amenities": [a.strip() for a in payload.get("amenities", []) if a.strip()],
        "nightly_rate": float(payload["nightly_rate"]),
        "photos": [],
        "created_at": now,
    }
    res = await db["room_types"].insert_one(doc)
    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.room_type_created",
        task_id=str(res.inserted_id),
        note=f"Created room type '{name}'",
    )
    return _serialize(doc)


async def update_room_type(
    db: TenantDatabase, room_type_id: str, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(room_type_id, "RoomType")
    existing = await db["room_types"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room type not found")
    name = payload["name"].strip()
    dup = await db["room_types"].find_one(
        {"_id": {"$ne": oid}, "name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}
    )
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Room type name already exists"
        )

    await db["room_types"].update_one(
        {"_id": oid},
        {
            "$set": {
                "name": name,
                "description": payload.get("description", "").strip(),
                "capacity": int(payload["capacity"]),
                "bed_type": payload["bed_type"].strip(),
                "amenities": [a.strip() for a in payload.get("amenities", []) if a.strip()],
                "nightly_rate": float(payload["nightly_rate"]),
                "updated_at": datetime.now(UTC),
            }
        },
    )
    if existing["name"] != name:
        await db["rooms"].update_many({"type": existing["name"]}, {"$set": {"type": name}})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.room_type_updated",
        task_id=room_type_id,
        note=f"Updated room type '{name}'",
    )
    updated = await db["room_types"].find_one({"_id": oid})
    return _serialize(updated)


async def delete_room_type(db: TenantDatabase, room_type_id: str, *, actor_id: str) -> None:
    oid = parse_object_id(room_type_id, "RoomType")
    existing = await db["room_types"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room type not found")
    in_use = await db["rooms"].count_documents({"type": existing["name"]})
    if in_use > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete room type '{existing['name']}': {in_use} room(s) use it",
        )
    bucket = db.gridfs_bucket("room_photos")
    for photo_id in existing.get("photos", []):
        await bucket.delete(str(photo_id))
    await db["room_types"].delete_one({"_id": oid})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.room_type_deleted",
        task_id=room_type_id,
        note=f"Deleted room type '{existing['name']}'",
    )


async def upload_room_type_photo(
    db: TenantDatabase,
    room_type_id: str,
    filename: str,
    raw_bytes: bytes,
    *,
    actor_id: str,
) -> dict[str, Any]:
    oid = parse_object_id(room_type_id, "RoomType")
    existing = await db["room_types"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room type not found")
    photos: list[str] = list(existing.get("photos") or [])
    if len(photos) >= MAX_ROOM_PHOTOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {MAX_ROOM_PHOTOS} photos allowed per room type",
        )
    webp_bytes = _resize_to_webp(raw_bytes)
    photo_id = await db.gridfs_bucket("room_photos").upload_bytes(
        filename or "room.webp",
        webp_bytes,
        content_type="image/webp",
        metadata={"room_type_id": room_type_id},
    )
    photos.append(photo_id)
    await db["room_types"].update_one({"_id": oid}, {"$set": {"photos": photos}})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.room_type_photo_added",
        task_id=room_type_id,
        note=f"Uploaded WebP photo ({len(webp_bytes) // 1024}KB) for '{existing['name']}'",
    )
    updated = await db["room_types"].find_one({"_id": oid})
    return _serialize(updated)


async def delete_room_type_photo(
    db: TenantDatabase, room_type_id: str, photo_id: str, *, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(room_type_id, "RoomType")
    existing = await db["room_types"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room type not found")
    photos = [p for p in (existing.get("photos") or []) if p != photo_id]
    await db.gridfs_bucket("room_photos").delete(photo_id)
    await db["room_types"].update_one({"_id": oid}, {"$set": {"photos": photos}})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.room_type_photo_deleted",
        task_id=room_type_id,
        note=f"Removed photo from '{existing['name']}'",
    )
    updated = await db["room_types"].find_one({"_id": oid})
    return _serialize(updated)


# ── Rooms ────────────────────────────────────────────────────────────────────


async def list_rooms(db: TenantDatabase) -> list[dict[str, Any]]:
    docs = await db["rooms"].find({}, sort=[("floor", 1), ("number", 1)]).to_list(length=2000)
    return [_serialize(d) for d in docs]


async def create_room(
    db: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    number = payload["number"].strip()
    if await db["rooms"].find_one({"number": number}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"Room {number} already exists"
        )
    doc = {
        "number": number,
        "floor": int(payload["floor"]),
        "type": payload["room_type"].strip(),
        "connecting_room": (payload.get("connecting_room") or "").strip() or None,
        "status": payload.get("status", "available"),
        "created_at": datetime.now(UTC),
    }
    res = await db["rooms"].insert_one(doc)
    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.room_created",
        task_id=str(res.inserted_id),
        note=f"Created room {number} ({doc['type']})",
    )
    return _serialize(doc)


async def create_rooms_range(
    db: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    f_start = int(payload["floor_start"])
    f_end = int(payload["floor_end"])
    per_floor = int(payload["rooms_per_floor"])
    if f_end < f_start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="End floor must be >= start floor"
        )
    if (f_end - f_start + 1) * per_floor > 500:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot create more than 500 rooms at once",
        )

    existing_docs = await db["rooms"].find({}, {"number": 1}).to_list(length=5000)
    existing_numbers = {str(d["number"]) for d in existing_docs}

    to_insert: list[dict[str, Any]] = []
    skipped: list[str] = []
    now = datetime.now(UTC)
    for floor in range(f_start, f_end + 1):
        for idx in range(1, per_floor + 1):
            num = f"{floor}{idx:02d}"
            if num in existing_numbers:
                skipped.append(num)
                continue
            existing_numbers.add(num)
            to_insert.append(
                {
                    "number": num,
                    "floor": floor,
                    "type": payload["room_type"].strip(),
                    "connecting_room": None,
                    "status": payload.get("status", "available"),
                    "created_at": now,
                }
            )
    if to_insert:
        await db["rooms"].insert_many(to_insert)
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.rooms_bulk_created",
        task_id=db.hotel_id,
        note=(
            "Added "
            f"{len(to_insert)}"
            " rooms (floors "
            f"{f_start}"
            "-"
            f"{f_end}"
            ", "
            f"{per_floor}"
            "/floor; skipped "
            f"{len(skipped)}"
            ")"
        ),
    )
    return {"created": len(to_insert), "skipped": skipped}


async def update_room(
    db: TenantDatabase, room_id: str, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(room_id, "Room")
    existing = await db["rooms"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")

    updates: dict[str, Any] = {}
    if payload.get("number") is not None:
        num = payload["number"].strip()
        if num != existing["number"] and await db["rooms"].find_one({"number": num}):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=f"Room {num} already exists"
            )
        updates["number"] = num
    if payload.get("floor") is not None:
        updates["floor"] = int(payload["floor"])
    if payload.get("room_type") is not None:
        updates["type"] = payload["room_type"].strip()
    if "connecting_room" in payload:
        updates["connecting_room"] = (payload.get("connecting_room") or "").strip() or None
    if payload.get("status") is not None:
        updates["status"] = payload["status"]

    if updates:
        await db["rooms"].update_one({"_id": oid}, {"$set": updates})
        await record_audit_event(
            db,
            actor_id=actor_id,
            actor_role="manager",
            actor_type="user",
            action="hotel_setup.room_updated",
            task_id=room_id,
            note=f"Updated room {updates.get('number', existing['number'])}",
        )
    updated = await db["rooms"].find_one({"_id": oid})
    return _serialize(updated)


async def delete_room(db: TenantDatabase, room_id: str, *, actor_id: str) -> None:
    oid = parse_object_id(room_id, "Room")
    existing = await db["rooms"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")
    res_count = await db["reservations"].count_documents(
        {"$or": [{"room_number": existing["number"]}, {"room_id": room_id}]}
    )
    if res_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete room {existing['number']}: {res_count} reservation(s) exist",
        )
    await db["rooms"].delete_one({"_id": oid})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.room_deleted",
        task_id=room_id,
        note=f"Deleted room {existing['number']}",
    )


# ── Restaurants & 14-Day Slot Generation ─────────────────────────────────────


async def list_restaurants(db: TenantDatabase) -> list[dict[str, Any]]:
    docs = await db["restaurants"].find({}, sort=[("name", 1)]).to_list(length=100)
    return [_serialize(d) for d in docs]


def _normalize_opening_hours(raw: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    base = _default_opening_hours()
    if not raw:
        return base
    for day in WEEKDAYS:
        entry = raw.get(day)
        if isinstance(entry, dict):
            closed = bool(entry.get("closed", False))
            open_t = str(entry.get("open", "07:00"))
            close_t = str(entry.get("close", "23:00"))
            if not closed and _parse_hhmm(close_t) <= _parse_hhmm(open_t):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Closing time must be after opening time for {day}",
                )
            base[day] = {"open": open_t, "close": close_t, "closed": closed}
    return base


async def generate_slots_for_restaurant(
    db: TenantDatabase, restaurant: dict[str, Any], *, days: int = 14
) -> int:
    """Ensure slots exist for the next `days` days without overwriting blocked/booked state."""
    rest_id = str(restaurant["_id"])
    slug = restaurant["slug"]
    name = restaurant["name"]
    opening_hours = restaurant.get("opening_hours") or _default_opening_hours()
    slot_length = int(restaurant.get("slot_length", 60))
    seats_per_slot = int(restaurant.get("seats_per_slot", 20))

    today = datetime.now(UTC).date()
    created_count = 0
    for offset in range(days):
        day_date = today + timedelta(days=offset)
        day_key = WEEKDAYS[day_date.weekday()]
        hours = opening_hours.get(day_key, {"open": "07:00", "close": "23:00", "closed": False})
        if hours.get("closed"):
            continue
        start_m = _parse_hhmm(hours["open"])
        end_m = _parse_hhmm(hours["close"])
        date_str = day_date.isoformat()

        t = start_m
        while t + slot_length <= end_m:
            time_str = _format_hhmm(t)
            res = await db["slots"].update_one(
                {"restaurant_slug": slug, "date": date_str, "time": time_str},
                {
                    "$setOnInsert": {
                        "restaurant_id": rest_id,
                        "restaurant_slug": slug,
                        "restaurant_name": name,
                        "date": date_str,
                        "time": time_str,
                        "seats_total": seats_per_slot,
                        "seats_booked": 0,
                        "blocked": False,
                        "created_at": datetime.now(UTC),
                    }
                },
                upsert=True,
            )
            if res.upserted_id is not None:
                created_count += 1
            t += slot_length
    return created_count


async def regenerate_all_restaurant_slots(db: TenantDatabase, *, days: int = 14) -> int:
    """Regenerate missing upcoming slots for every restaurant in a tenant."""
    restaurants = await db["restaurants"].find({}).to_list(length=100)
    total = 0
    for rest in restaurants:
        total += await generate_slots_for_restaurant(db, rest, days=days)
    return total


async def create_restaurant(
    db: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    name = payload["name"].strip()
    slug = _slugify(name)
    if await db["restaurants"].find_one({"slug": slug}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Restaurant with this name already exists"
        )
    hours = _normalize_opening_hours(payload.get("opening_hours"))
    doc = {
        "name": name,
        "slug": slug,
        "cuisine": payload["cuisine"].strip(),
        "opening_hours": hours,
        "slot_length": int(payload["slot_length"]),
        "seats_per_slot": int(payload["seats_per_slot"]),
        "max_party_size": int(payload["max_party_size"]),
        "in_room_dining": bool(payload.get("in_room_dining", False)),
        "auto_confirm": bool(payload.get("auto_confirm", True)),
        "min_lead_hours": int(payload.get("min_lead_hours", 2)),
        "cancel_cutoff_hours": int(payload.get("cancel_cutoff_hours", 2)),
        "approval_above_party": int(payload.get("approval_above_party", 8)),
        "request_timeout_minutes": int(payload.get("request_timeout_minutes", 60)),
        "created_at": datetime.now(UTC),
    }
    res = await db["restaurants"].insert_one(doc)
    doc["_id"] = res.inserted_id
    slots_created = await generate_slots_for_restaurant(db, doc, days=14)
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.restaurant_created",
        task_id=str(res.inserted_id),
        note=f"Created restaurant '{name}' ({slots_created} slots generated for 14 days)",
    )
    return _serialize(doc)


async def update_restaurant(
    db: TenantDatabase, restaurant_id: str, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(restaurant_id, "Restaurant")
    existing = await db["restaurants"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    name = payload["name"].strip()
    hours = _normalize_opening_hours(payload.get("opening_hours"))
    await db["restaurants"].update_one(
        {"_id": oid},
        {
            "$set": {
                "name": name,
                "cuisine": payload["cuisine"].strip(),
                "opening_hours": hours,
                "slot_length": int(payload["slot_length"]),
                "seats_per_slot": int(payload["seats_per_slot"]),
                "max_party_size": int(payload["max_party_size"]),
                "in_room_dining": bool(payload.get("in_room_dining", False)),
                "auto_confirm": bool(payload.get("auto_confirm", True)),
                "min_lead_hours": int(payload.get("min_lead_hours", 2)),
                "cancel_cutoff_hours": int(payload.get("cancel_cutoff_hours", 2)),
                "approval_above_party": int(payload.get("approval_above_party", 8)),
                "request_timeout_minutes": int(payload.get("request_timeout_minutes", 60)),
                "updated_at": datetime.now(UTC),
            }
        },
    )
    updated = await db["restaurants"].find_one({"_id": oid})
    await generate_slots_for_restaurant(db, updated, days=14)
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.restaurant_updated",
        task_id=restaurant_id,
        note=f"Updated restaurant '{name}'",
    )
    return _serialize(updated)


async def list_restaurant_slots(
    db: TenantDatabase, restaurant_id: str, date_str: str | None = None
) -> list[dict[str, Any]]:
    oid = parse_object_id(restaurant_id, "Restaurant")
    rest = await db["restaurants"].find_one({"_id": oid})
    if rest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    filt: dict[str, Any] = {"restaurant_slug": rest["slug"]}
    if date_str:
        filt["date"] = date_str
    docs = await db["slots"].find(filt, sort=[("date", 1), ("time", 1)]).to_list(length=1000)
    return [_serialize(d) for d in docs]


async def update_slot(
    db: TenantDatabase, slot_id: str, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(slot_id, "Slot")
    existing = await db["slots"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Slot not found")
    updates: dict[str, Any] = {}
    if payload.get("blocked") is not None:
        updates["blocked"] = bool(payload["blocked"])
    if payload.get("seats_total") is not None:
        updates["seats_total"] = int(payload["seats_total"])
    if updates:
        await db["slots"].update_one({"_id": oid}, {"$set": updates})
        await record_audit_event(
            db,
            actor_id=actor_id,
            actor_role="manager",
            actor_type="user",
            action="hotel_setup.slot_updated",
            task_id=slot_id,
            note=(
                f"Updated slot {existing['restaurant_name']} {existing['date']} {existing['time']}"
            ),
        )
    updated = await db["slots"].find_one({"_id": oid})
    return _serialize(updated)


# ── Inventory ────────────────────────────────────────────────────────────────


async def list_inventory(db: TenantDatabase) -> list[dict[str, Any]]:
    docs = await db["inventory"].find({}, sort=[("category", 1), ("name", 1)]).to_list(length=1000)
    return [_serialize(d) for d in docs]


async def create_inventory_item(
    db: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    name = payload["name"].strip()
    sku = _sku_from_name(name)
    if await db["inventory"].find_one(
        {"$or": [{"sku": sku}, {"name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}]}
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"Inventory item '{name}' already exists"
        )
    doc = {
        "sku": sku,
        "name": name,
        "category": payload["category"].strip(),
        "unit": payload["unit"].strip(),
        "stock": int(payload["stock"]),
        "min_threshold": int(payload["low_threshold"]),
        "low_threshold": int(payload["low_threshold"]),
        "substitutes": [s.strip() for s in payload.get("substitutes", []) if s.strip()],
        "created_at": datetime.now(UTC),
    }
    res = await db["inventory"].insert_one(doc)
    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.inventory_created",
        task_id=str(res.inserted_id),
        note=f"Created inventory item '{name}' (stock {doc['stock']} {doc['unit']})",
    )
    return _serialize(doc)


async def update_inventory_item(
    db: TenantDatabase, item_id: str, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(item_id, "Inventory")
    existing = await db["inventory"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Inventory item not found"
        )
    updates: dict[str, Any] = {}
    if payload.get("name") is not None:
        updates["name"] = payload["name"].strip()
    if payload.get("category") is not None:
        updates["category"] = payload["category"].strip()
    if payload.get("unit") is not None:
        updates["unit"] = payload["unit"].strip()
    if payload.get("low_threshold") is not None:
        updates["low_threshold"] = int(payload["low_threshold"])
        updates["min_threshold"] = int(payload["low_threshold"])
    if payload.get("substitutes") is not None:
        updates["substitutes"] = [s.strip() for s in payload["substitutes"] if s.strip()]
    if updates:
        await db["inventory"].update_one({"_id": oid}, {"$set": updates})
        await record_audit_event(
            db,
            actor_id=actor_id,
            actor_role="manager",
            actor_type="user",
            action="hotel_setup.inventory_updated",
            task_id=item_id,
            note=f"Updated inventory item '{updates.get('name', existing['name'])}'",
        )
    updated = await db["inventory"].find_one({"_id": oid})
    return _serialize(updated)


async def restock_inventory_item(
    db: TenantDatabase, item_id: str, amount: int, note: str, *, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(item_id, "Inventory")
    existing = await db["inventory"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Inventory item not found"
        )
    new_stock = int(existing.get("stock", 0)) + int(amount)
    threshold = int(existing.get("low_threshold", existing.get("min_threshold", 0)))
    updates: dict[str, Any] = {"stock": new_stock, "updated_at": datetime.now(UTC)}
    if new_stock > threshold:
        updates["low_stock_alerted"] = False
    await db["inventory"].update_one({"_id": oid}, {"$set": updates})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="inventory.restocked",
        task_id=item_id,
        note=(
            "Restocked '"
            f"{existing['name']}"
            "' +"
            f"{amount}"
            " -> "
            f"{new_stock}"
            f"{(f' ({note})' if note else '')}"
        ),
    )
    updated = await db["inventory"].find_one({"_id": oid})
    return _serialize(updated)


async def adjust_inventory_item(
    db: TenantDatabase, item_id: str, delta: int, reason: str, *, actor_id: str
) -> dict[str, Any]:
    if delta == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Adjustment delta cannot be 0"
        )
    oid = parse_object_id(item_id, "Inventory")
    existing = await db["inventory"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Inventory item not found"
        )
    new_stock = int(existing.get("stock", 0)) + int(delta)
    if new_stock < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Stock cannot go below 0"
        )
    threshold = int(existing.get("low_threshold", existing.get("min_threshold", 0)))
    updates: dict[str, Any] = {"stock": new_stock, "updated_at": datetime.now(UTC)}
    if new_stock > threshold:
        updates["low_stock_alerted"] = False
    await db["inventory"].update_one({"_id": oid}, {"$set": updates})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="inventory.adjusted",
        task_id=item_id,
        note=f"Adjusted '{existing['name']}' ({delta:+d} -> {new_stock}): {reason.strip()}",
    )
    updated = await db["inventory"].find_one({"_id": oid})
    return _serialize(updated)


# ── Departments & SLA ────────────────────────────────────────────────────────


async def get_departments_config(db: TenantDatabase) -> dict[str, Any]:
    """Return per-department SLA targets and staff capacities."""
    sla_doc = await db["settings"].find_one({"key": "departments_sla"}) or {}
    cap_doc = await db["settings"].find_one({"key": "department_capacities"}) or {}
    stored_depts = (
        sla_doc.get("departments") if isinstance(sla_doc.get("departments"), dict) else {}
    )
    stored_caps = cap_doc.get("capacities") if isinstance(cap_doc.get("capacities"), dict) else {}

    result: dict[str, Any] = {}
    for dept in DEFAULT_DEPARTMENT_NAMES:
        d = stored_depts.get(dept, {})
        sla = d.get("sla") if isinstance(d.get("sla"), dict) else {}
        result[dept] = {
            "sla": {
                prio: {
                    "acknowledge_minutes": int(
                        sla.get(prio, {}).get(
                            "acknowledge_minutes", DEFAULT_PRIORITY_SLA[prio]["acknowledge_minutes"]
                        )
                    ),
                    "complete_minutes": int(
                        sla.get(prio, {}).get(
                            "complete_minutes", DEFAULT_PRIORITY_SLA[prio]["complete_minutes"]
                        )
                    ),
                }
                for prio in ("low", "normal", "high", "urgent")
            },
            "staff_capacity": int(d.get("staff_capacity", stored_caps.get(dept, 2))),
        }
    return {"departments": result}


async def update_departments_config(
    db: TenantDatabase, departments: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    capacities = {dept: int(cfg["staff_capacity"]) for dept, cfg in departments.items()}
    await db["settings"].update_one(
        {"key": "departments_sla"},
        {
            "$set": {
                "key": "departments_sla",
                "departments": departments,
                "updated_at": datetime.now(UTC),
            }
        },
        upsert=True,
    )
    await db["settings"].update_one(
        {"key": "department_capacities"},
        {
            "$set": {
                "key": "department_capacities",
                "capacities": capacities,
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
        action="hotel_setup.departments_sla_updated",
        task_id=db.hotel_id,
        note="Updated department SLA targets and staff capacity defaults",
    )
    return await get_departments_config(db)


# ── Approval Rules ───────────────────────────────────────────────────────────


async def get_approval_rules(db: TenantDatabase) -> dict[str, Any]:
    doc = await db["settings"].find_one({"key": "approval_rules"}) or {}
    stored = doc.get("rules") if isinstance(doc.get("rules"), dict) else {}
    items = [
        {
            "key": action_type,
            "description": rule_desc,
            "enabled": bool(stored.get(action_type, True)),
        }
        for action_type, rule_desc, _ in RESTRICTED_ACTION_RULES
    ]
    return {"rules": items}


async def update_approval_rules(
    db: TenantDatabase, rules: dict[str, bool], *, actor_id: str
) -> dict[str, Any]:
    valid_keys = {r[0] for r in RESTRICTED_ACTION_RULES}
    clean = {k: bool(v) for k, v in rules.items() if k in valid_keys}
    await db["settings"].update_one(
        {"key": "approval_rules"},
        {"$set": {"key": "approval_rules", "rules": clean, "updated_at": datetime.now(UTC)}},
        upsert=True,
    )
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.approval_rules_updated",
        task_id=db.hotel_id,
        note="Updated manager approval rules",
    )
    return await get_approval_rules(db)


# ── Hotel Info Base ──────────────────────────────────────────────────────────


async def list_hotel_info(db: TenantDatabase) -> list[dict[str, Any]]:
    docs = await db["hotel_info"].find({}, sort=[("language", 1), ("title", 1)]).to_list(length=500)
    return [_serialize(d) for d in docs]


async def create_hotel_info(
    db: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    doc = {
        "title": payload["title"].strip(),
        "text": payload["text"].strip(),
        "language": payload["language"].strip().lower(),
        "public": bool(payload.get("public", True)),
        "created_at": datetime.now(UTC),
    }
    res = await db["hotel_info"].insert_one(doc)
    doc["_id"] = res.inserted_id
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.info_created",
        task_id=str(res.inserted_id),
        note=f"Added hotel info '{doc['title']}' ({doc['language']})",
    )
    return _serialize(doc)


async def update_hotel_info(
    db: TenantDatabase, entry_id: str, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    oid = parse_object_id(entry_id, "HotelInfo")
    existing = await db["hotel_info"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Hotel info entry not found"
        )
    await db["hotel_info"].update_one(
        {"_id": oid},
        {
            "$set": {
                "title": payload["title"].strip(),
                "text": payload["text"].strip(),
                "language": payload["language"].strip().lower(),
                "public": bool(payload.get("public", True)),
                "updated_at": datetime.now(UTC),
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.info_updated",
        task_id=entry_id,
        note=f"Updated hotel info '{payload['title'].strip()}'",
    )
    updated = await db["hotel_info"].find_one({"_id": oid})
    return _serialize(updated)


async def delete_hotel_info(db: TenantDatabase, entry_id: str, *, actor_id: str) -> None:
    oid = parse_object_id(entry_id, "HotelInfo")
    existing = await db["hotel_info"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Hotel info entry not found"
        )
    await db["hotel_info"].delete_one({"_id": oid})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.info_deleted",
        task_id=entry_id,
        note=f"Deleted hotel info '{existing['title']}'",
    )


# ── CSV Preview & Commit (Rooms & Inventory) ─────────────────────────────────


async def preview_rooms_csv(db: TenantDatabase, csv_text: str) -> dict[str, Any]:
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    existing = {
        str(d["number"]) for d in await db["rooms"].find({}, {"number": 1}).to_list(length=5000)
    }
    seen: set[str] = set()
    valid_rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    valid_statuses = {"available", "occupied", "maintenance", "inactive"}

    for idx, row in enumerate(reader, start=2):
        num = str(row.get("number") or "").strip()
        floor_raw = str(row.get("floor") or "").strip()
        rtype = str(row.get("room_type") or row.get("type") or "").strip()
        conn = str(row.get("connecting_room") or "").strip() or None
        st = str(row.get("status") or "available").strip().lower() or "available"

        row_errs: list[str] = []
        if not num:
            row_errs.append("Missing room number")
        elif num in existing or num in seen:
            row_errs.append(f"Duplicate room number '{num}'")
        try:
            floor = int(floor_raw)
            if not (-5 <= floor <= 200):
                row_errs.append("Floor out of range (-5..200)")
        except ValueError:
            floor = 0
            row_errs.append("Floor must be an integer")
        if not rtype:
            row_errs.append("Missing room_type")
        if st not in valid_statuses:
            row_errs.append(f"Invalid status '{st}'")

        if row_errs:
            errors.append({"row": idx, "error": "; ".join(row_errs), "data": dict(row)})
        else:
            seen.add(num)
            valid_rows.append(
                {
                    "number": num,
                    "floor": floor,
                    "room_type": rtype,
                    "connecting_room": conn,
                    "status": st,
                }
            )
    return {"total_rows": len(valid_rows) + len(errors), "valid_rows": valid_rows, "errors": errors}


async def commit_rooms_csv(
    db: TenantDatabase, rows: list[dict[str, Any]], *, actor_id: str
) -> dict[str, Any]:
    existing = {
        str(d["number"]) for d in await db["rooms"].find({}, {"number": 1}).to_list(length=5000)
    }
    now = datetime.now(UTC)
    docs: list[dict[str, Any]] = []
    for row in rows:
        num = str(row.get("number") or "").strip()
        if not num or num in existing:
            continue
        existing.add(num)
        docs.append(
            {
                "number": num,
                "floor": int(row["floor"]),
                "type": str(row.get("room_type") or row.get("type") or "Standard").strip(),
                "connecting_room": (str(row.get("connecting_room") or "").strip() or None),
                "status": str(row.get("status") or "available"),
                "created_at": now,
            }
        )
    if docs:
        await db["rooms"].insert_many(docs)
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.rooms_csv_imported",
        task_id=db.hotel_id,
        note=f"Imported {len(docs)} rooms via CSV",
    )
    return {"imported": len(docs)}


async def preview_inventory_csv(db: TenantDatabase, csv_text: str) -> dict[str, Any]:
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    existing = {
        str(d.get("name", "")).strip().lower()
        for d in await db["inventory"].find({}, {"name": 1}).to_list(length=2000)
    }
    seen: set[str] = set()
    valid_rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for idx, row in enumerate(reader, start=2):
        name = str(row.get("name") or "").strip()
        category = str(row.get("category") or "").strip()
        unit = str(row.get("unit") or "pcs").strip() or "pcs"
        stock_raw = str(row.get("stock") or "").strip()
        thresh_raw = str(row.get("low_threshold") or row.get("min_threshold") or "0").strip()
        subs_raw = str(row.get("substitutes") or "").strip()

        row_errs: list[str] = []
        if not name:
            row_errs.append("Missing item name")
        elif name.lower() in existing or name.lower() in seen:
            row_errs.append(f"Duplicate item '{name}'")
        if not category:
            row_errs.append("Missing category")
        try:
            stock = int(stock_raw)
            if stock < 0:
                row_errs.append("Stock must be >= 0")
        except ValueError:
            stock = 0
            row_errs.append("Stock must be an integer")
        try:
            low_threshold = int(thresh_raw)
            if low_threshold < 0:
                row_errs.append("low_threshold must be >= 0")
        except ValueError:
            low_threshold = 0
            row_errs.append("low_threshold must be an integer")

        if row_errs:
            errors.append({"row": idx, "error": "; ".join(row_errs), "data": dict(row)})
        else:
            seen.add(name.lower())
            valid_rows.append(
                {
                    "name": name,
                    "category": category,
                    "unit": unit,
                    "stock": stock,
                    "low_threshold": low_threshold,
                    "substitutes": [s.strip() for s in subs_raw.split(";") if s.strip()],
                }
            )
    return {"total_rows": len(valid_rows) + len(errors), "valid_rows": valid_rows, "errors": errors}


async def commit_inventory_csv(
    db: TenantDatabase, rows: list[dict[str, Any]], *, actor_id: str
) -> dict[str, Any]:
    existing = {
        str(d.get("name", "")).strip().lower()
        for d in await db["inventory"].find({}, {"name": 1}).to_list(length=2000)
    }
    now = datetime.now(UTC)
    docs: list[dict[str, Any]] = []
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name or name.lower() in existing:
            continue
        existing.add(name.lower())
        docs.append(
            {
                "sku": _sku_from_name(name),
                "name": name,
                "category": str(row.get("category") or "general").strip(),
                "unit": str(row.get("unit") or "pcs").strip(),
                "stock": int(row["stock"]),
                "min_threshold": int(row["low_threshold"]),
                "low_threshold": int(row["low_threshold"]),
                "substitutes": list(row.get("substitutes") or []),
                "created_at": now,
            }
        )
    if docs:
        await db["inventory"].insert_many(docs)
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="hotel_setup.inventory_csv_imported",
        task_id=db.hotel_id,
        note=f"Imported {len(docs)} inventory items via CSV",
    )
    return {"imported": len(docs)}
