"""B1 Public hotel page, 3-size WebP gallery, leads inbox, and concierge overview service."""

import io
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from fastapi import HTTPException, status
from PIL import Image, ImageOps
from pymongo.asynchronous.database import AsyncDatabase

from app.hotel_setup_service import get_hotel_profile
from app.platform import get_hotel_by_slug, serialize_hotel
from app.safety import mask_email
from app.task_service import parse_object_id, record_audit_event
from app.tenant import TenantDatabase, tenant_db

MAX_PUBLIC_GALLERY = 12
MAX_PHOTO_BYTES = 200 * 1024
DEFAULT_DAILY_AI_BUDGET = 300
PHOTO_VARIANT_WIDTHS: dict[str, int] = {
    "thumb": 400,
    "medium": 960,
    "large": 1600,
}

_RATE_WINDOWS: dict[str, deque[float]] = defaultdict(deque)


def check_rate_limit(bucket_key: str, *, limit: int, window_seconds: int = 60) -> None:
    """Enforce an in-memory sliding-window rate limit for public endpoints."""
    now = time.monotonic()
    q = _RATE_WINDOWS[bucket_key]
    cutoff = now - window_seconds
    while q and q[0] < cutoff:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait a moment and try again.",
        )
    q.append(now)


def _encode_webp_under_limit(img: Image.Image, max_width: int) -> bytes:
    """Resize copy to max_width and encode as WebP <= 200KB."""
    work = img.copy()
    if work.width > max_width:
        ratio = max_width / float(work.width)
        work = work.resize((max_width, max(1, int(work.height * ratio))), Image.Resampling.LANCZOS)

    for quality in (82, 70, 58, 45, 32):
        buf = io.BytesIO()
        work.save(buf, format="WEBP", quality=quality, method=6)
        data = buf.getvalue()
        if len(data) <= MAX_PHOTO_BYTES:
            return data

    work.thumbnail((min(max_width, 720), min(max_width, 720)), Image.Resampling.LANCZOS)
    for quality in (55, 40, 28):
        buf = io.BytesIO()
        work.save(buf, format="WEBP", quality=quality, method=6)
        data = buf.getvalue()
        if len(data) <= MAX_PHOTO_BYTES:
            return data

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Image exceeds 200KB even after WebP compression",
    )


def _resize_to_webp_variants(raw_bytes: bytes) -> dict[str, bytes]:
    """Produce thumb, medium, and large WebP variants (each <= 200KB)."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            return {
                variant: _encode_webp_under_limit(img, width)
                for variant, width in PHOTO_VARIANT_WIDTHS.items()
            }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid image file: {exc}",
        ) from exc


def _serialize_doc(doc: dict[str, Any]) -> dict[str, Any]:
    out = dict(doc)
    if "_id" in out:
        out["id"] = str(out.pop("_id"))
    for key, val in list(out.items()):
        if isinstance(val, datetime):
            out[key] = val.isoformat()
    return out


# ── Manager: Public Page Settings & Gallery ─────────────────────────────────


async def get_public_page_settings(db: TenantDatabase) -> dict[str, Any]:
    """Return manager's public page settings and ordered gallery metadata."""
    settings_doc = await db["settings"].find_one({"key": "public_page"}) or {}
    photos = (
        await db["public_photos"]
        .find({}, sort=[("order", 1), ("created_at", 1)])
        .to_list(length=MAX_PUBLIC_GALLERY)
    )
    gallery = [
        {
            "id": str(p["_id"]),
            "filename": p.get("filename", "photo.webp"),
            "order": int(p.get("order", idx)),
            "sizes": p.get("sizes") or {},
            "created_at": p["created_at"].isoformat()
            if isinstance(p.get("created_at"), datetime)
            else None,
        }
        for idx, p in enumerate(photos)
    ]
    return {
        "published": bool(settings_doc.get("published", False)),
        "tagline": str(settings_doc.get("tagline") or ""),
        "about": str(settings_doc.get("about") or ""),
        "hero_photo_id": settings_doc.get("hero_photo_id"),
        "daily_ai_budget": int(settings_doc.get("daily_ai_budget") or DEFAULT_DAILY_AI_BUDGET),
        "gallery": gallery,
    }


async def update_public_page_settings(
    db: TenantDatabase, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    """Update publish toggle, tagline, about text, hero photo, and daily AI budget."""
    hero_photo_id = payload.get("hero_photo_id")
    if hero_photo_id:
        oid = parse_object_id(str(hero_photo_id), "PublicPhoto")
        exists = await db["public_photos"].find_one({"_id": oid})
        if exists is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Hero photo not found"
            )
        hero_photo_id = str(oid)
    else:
        hero_photo_id = None

    update_fields = {
        "key": "public_page",
        "published": bool(payload.get("published", False)),
        "tagline": str(payload.get("tagline") or "").strip(),
        "about": str(payload.get("about") or "").strip(),
        "hero_photo_id": hero_photo_id,
        "daily_ai_budget": int(payload.get("daily_ai_budget") or DEFAULT_DAILY_AI_BUDGET),
        "updated_at": datetime.now(UTC),
    }
    await db["settings"].update_one(
        {"key": "public_page"},
        {"$set": update_fields},
        upsert=True,
    )
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="public_page.updated",
        task_id=db.hotel_id,
        note=(
            "Published="
            f"{update_fields['published']}"
            ", daily_ai_budget="
            f"{update_fields['daily_ai_budget']}"
        ),
    )
    return await get_public_page_settings(db)


async def upload_public_photo(
    db: TenantDatabase, filename: str, raw_bytes: bytes, *, actor_id: str
) -> dict[str, Any]:
    """Resize uploaded image into 3 WebP variants (<=200KB each) and store per hotel."""
    current_count = await db["public_photos"].count_documents({})
    if current_count >= MAX_PUBLIC_GALLERY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {MAX_PUBLIC_GALLERY} gallery images allowed",
        )

    variants = _resize_to_webp_variants(raw_bytes)
    bucket = db.gridfs_bucket("public_photos")
    gridfs_ids: dict[str, str] = {}
    sizes: dict[str, int] = {}
    base_name = (filename or "gallery").rsplit(".", 1)[0]
    for variant_name, webp_bytes in variants.items():
        file_id = await bucket.upload_bytes(
            f"{base_name}-{variant_name}.webp",
            webp_bytes,
            content_type="image/webp",
            metadata={"variant": variant_name},
        )
        gridfs_ids[variant_name] = file_id
        sizes[variant_name] = len(webp_bytes)

    now = datetime.now(UTC)
    doc = {
        "filename": f"{base_name}.webp",
        "order": current_count,
        "gridfs_ids": gridfs_ids,
        "sizes": sizes,
        "created_at": now,
    }
    res = await db["public_photos"].insert_one(doc)
    photo_id = str(res.inserted_id)

    # Auto-assign hero if none set yet
    settings_doc = await db["settings"].find_one({"key": "public_page"}) or {}
    if not settings_doc.get("hero_photo_id"):
        await db["settings"].update_one(
            {"key": "public_page"},
            {"$set": {"key": "public_page", "hero_photo_id": photo_id, "updated_at": now}},
            upsert=True,
        )

    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="public_page.photo_uploaded",
        task_id=photo_id,
        note=f"Uploaded WebP gallery photo ({sizes['large'] // 1024}KB large)",
    )
    return await get_public_page_settings(db)


async def reorder_public_photos(
    db: TenantDatabase, photo_ids: list[str], *, actor_id: str
) -> dict[str, Any]:
    """Reorder public gallery photos for the hotel."""
    for idx, pid in enumerate(photo_ids):
        oid = parse_object_id(pid, "PublicPhoto")
        await db["public_photos"].update_one({"_id": oid}, {"$set": {"order": idx}})
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="public_page.photos_reordered",
        task_id=db.hotel_id,
        note=f"Reordered {len(photo_ids)} gallery photos",
    )
    return await get_public_page_settings(db)


async def delete_public_photo(
    db: TenantDatabase, photo_id: str, *, actor_id: str
) -> dict[str, Any]:
    """Delete a public gallery photo and all 3 GridFS variants."""
    oid = parse_object_id(photo_id, "PublicPhoto")
    existing = await db["public_photos"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found")

    bucket = db.gridfs_bucket("public_photos")
    for fid in (existing.get("gridfs_ids") or {}).values():
        await bucket.delete(str(fid))
    await db["public_photos"].delete_one({"_id": oid})

    settings_doc = await db["settings"].find_one({"key": "public_page"}) or {}
    if settings_doc.get("hero_photo_id") == photo_id:
        next_photo = await db["public_photos"].find_one({}, sort=[("order", 1)])
        await db["settings"].update_one(
            {"key": "public_page"},
            {"$set": {"hero_photo_id": str(next_photo["_id"]) if next_photo else None}},
        )

    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="public_page.photo_deleted",
        task_id=photo_id,
        note="Deleted public gallery photo",
    )
    return await get_public_page_settings(db)


async def download_manager_public_photo(
    db: TenantDatabase, photo_id: str, size: str = "large"
) -> tuple[bytes, str] | None:
    """Download a public gallery photo variant for manager preview (even when unpublished)."""
    oid = parse_object_id(photo_id, "PublicPhoto")
    doc = await db["public_photos"].find_one({"_id": oid})
    if doc is None:
        return None
    gridfs_ids = doc.get("gridfs_ids") or {}
    target_id = gridfs_ids.get(size) or gridfs_ids.get("large") or gridfs_ids.get("medium")
    if not target_id:
        return None
    return await db.gridfs_bucket("public_photos").download_bytes(str(target_id))


# ── Manager: Leads Inbox & Concierge Overview ───────────────────────────────


async def list_manager_leads(
    db: TenantDatabase, status_filter: str | None = None
) -> list[dict[str, Any]]:
    """List hotel enquiry leads with masked emails."""
    filt: dict[str, Any] = {}
    if status_filter in ("new", "contacted", "closed"):
        filt["status"] = status_filter
    docs = await db["public_leads"].find(filt, sort=[("created_at", -1)]).to_list(length=300)
    results: list[dict[str, Any]] = []
    for doc in docs:
        results.append(
            {
                "id": str(doc["_id"]),
                "name": doc.get("name", ""),
                "masked_email": mask_email(str(doc.get("email") or "")),
                "phone": doc.get("phone"),
                "message": doc.get("message", ""),
                "check_in": doc.get("check_in"),
                "check_out": doc.get("check_out"),
                "guests": doc.get("guests"),
                "status": doc.get("status", "new"),
                "notes": doc.get("notes", ""),
                "created_at": doc["created_at"].isoformat()
                if isinstance(doc.get("created_at"), datetime)
                else None,
                "updated_at": doc["updated_at"].isoformat()
                if isinstance(doc.get("updated_at"), datetime)
                else None,
            }
        )
    return results


async def reveal_lead_email(db: TenantDatabase, lead_id: str, *, actor_id: str) -> dict[str, str]:
    """Return full unmasked lead email and record an audit event."""
    oid = parse_object_id(lead_id, "Lead")
    doc = await db["public_leads"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="lead.email_revealed",
        task_id=lead_id,
        note=f"Revealed email for lead '{doc.get('name', '')}'",
    )
    return {"id": lead_id, "email": str(doc.get("email") or "")}


async def update_manager_lead(
    db: TenantDatabase, lead_id: str, payload: dict[str, Any], *, actor_id: str
) -> dict[str, Any]:
    """Update lead status and manager notes."""
    oid = parse_object_id(lead_id, "Lead")
    existing = await db["public_leads"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
    now = datetime.now(UTC)
    await db["public_leads"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": payload["status"],
                "notes": str(payload.get("notes") or "").strip(),
                "updated_at": now,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role="manager",
        actor_type="user",
        action="lead.updated",
        task_id=lead_id,
        note=f"Lead status -> {payload['status']}",
    )
    updated = await db["public_leads"].find_one({"_id": oid})
    return {
        "id": str(updated["_id"]),
        "name": updated.get("name", ""),
        "masked_email": mask_email(str(updated.get("email") or "")),
        "phone": updated.get("phone"),
        "message": updated.get("message", ""),
        "check_in": updated.get("check_in"),
        "check_out": updated.get("check_out"),
        "guests": updated.get("guests"),
        "status": updated.get("status", "new"),
        "notes": updated.get("notes", ""),
        "created_at": updated["created_at"].isoformat()
        if isinstance(updated.get("created_at"), datetime)
        else None,
        "updated_at": updated["updated_at"].isoformat()
        if isinstance(updated.get("updated_at"), datetime)
        else None,
    }


async def get_hotel_daily_ai_usage(raw_db: AsyncDatabase, hotel_id: str) -> tuple[int, int]:
    """Return (today_llm_calls, daily_ai_budget) for a hotel."""
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    usage_doc = await raw_db["usage"].find_one({"hotel_id": hotel_id, "date": today})
    today_calls = int((usage_doc or {}).get("llm_calls") or 0)
    settings_doc = await raw_db["settings"].find_one({"hotel_id": hotel_id, "key": "public_page"})
    budget = int((settings_doc or {}).get("daily_ai_budget") or DEFAULT_DAILY_AI_BUDGET)
    return today_calls, budget


async def get_manager_concierge_overview(
    raw_db: AsyncDatabase, db: TenantDatabase, *, days: int = 7
) -> dict[str, Any]:
    """Return read-only concierge conversations, today's AI usage, and 7/30-day assisted
    booking funnel.
    """
    today_calls, daily_budget = await get_hotel_daily_ai_usage(raw_db, db.hotel_id)
    sessions = await db["concierge_sessions"].find({}, sort=[("updated_at", -1)]).to_list(length=50)

    since = datetime.now(UTC) - timedelta(days=days)
    period_sessions = (
        await db["concierge_sessions"].find({"created_at": {"$gte": since}}).to_list(length=1000)
    )
    conversations_count = len(period_sessions)
    proposals_count = sum(1 for s in period_sessions if int(s.get("proposals_count") or 0) > 0)

    concierge_bookings = (
        await db["bookings"]
        .find({"source": "concierge", "created_at": {"$gte": since}})
        .to_list(length=1000)
    )
    holds_count = len(concierge_bookings)
    paid_bookings = [b for b in concierge_bookings if b.get("payment_status") == "paid"]
    paid_count = len(paid_bookings)
    assisted_revenue = round(
        sum(float((b.get("price_snapshot") or {}).get("total") or 0.0) for b in paid_bookings),
        2,
    )
    profile = await get_hotel_profile(db, db.hotel_id)
    currency = str(profile.get("currency") or "AED")
    conversion_rate = (
        round((paid_count / conversations_count) * 100.0, 1) if conversations_count else 0.0
    )

    dropoffs = [
        ("Conversation → Proposal", max(0, conversations_count - proposals_count)),
        ("Proposal → Hold", max(0, proposals_count - holds_count)),
        ("Hold → Paid", max(0, holds_count - paid_count)),
    ]
    top_dropoff = max(dropoffs, key=lambda x: x[1])[0] if conversations_count > 0 else "—"

    items: list[dict[str, Any]] = []
    for sess in sessions:
        sid = str(sess.get("session_id") or "")
        msgs = (
            await db["concierge_messages"]
            .find({"session_id": sid}, sort=[("created_at", 1)])
            .to_list(length=60)
        )
        serialized_msgs = [
            {
                "role": m.get("role", "visitor"),
                "content": m.get("content", ""),
                "error_type": m.get("error_type"),
                "created_at": m["created_at"].isoformat()
                if isinstance(m.get("created_at"), datetime)
                else None,
            }
            for m in msgs
        ]
        items.append(
            {
                "session_id": sid,
                "language": sess.get("language", "en"),
                "last_error_type": sess.get("last_error_type"),
                "message_count": len(serialized_msgs),
                "preview": serialized_msgs[-1]["content"][:120] if serialized_msgs else "",
                "updated_at": sess["updated_at"].isoformat()
                if isinstance(sess.get("updated_at"), datetime)
                else None,
                "messages": serialized_msgs,
            }
        )

    return {
        "today_calls": today_calls,
        "daily_budget": daily_budget,
        "funnel": {
            "days": days,
            "conversations": conversations_count,
            "proposals": proposals_count,
            "holds": holds_count,
            "paid": paid_count,
            "conversion_rate": conversion_rate,
            "top_dropoff": top_dropoff,
            "assisted_revenue": assisted_revenue,
            "currency": currency,
        },
        "sessions": items,
    }


# ── Public Resolution & Data ────────────────────────────────────────────────


async def list_published_hotels(raw_db: AsyncDatabase) -> list[dict[str, Any]]:
    """Return public-safe summary cards for all active and published hotels."""
    hotel_docs = (
        await raw_db["hotels"].find({"status": "active"}, sort=[("name", 1)]).to_list(length=100)
    )
    items: list[dict[str, Any]] = []
    for hotel_doc in hotel_docs:
        hotel = serialize_hotel(hotel_doc)
        tdb = tenant_db(raw_db, hotel["id"])
        pub_settings = await tdb["settings"].find_one({"key": "public_page"}) or {}
        if not pub_settings.get("published"):
            continue
        profile = await get_hotel_profile(tdb, hotel["id"])
        hero_photo_id = pub_settings.get("hero_photo_id")
        if not hero_photo_id:
            first_photo = await tdb["public_photos"].find_one(
                {}, sort=[("order", 1), ("created_at", 1)]
            )
            if first_photo:
                hero_photo_id = str(first_photo["_id"])

        rt_docs = await tdb["room_types"].find({}).to_list(length=100)
        rates = [
            float(r)
            for rt in rt_docs
            if (
                r := (
                    rt.get("nightly_rate")
                    if rt.get("nightly_rate") is not None
                    else rt.get("rate_per_night")
                )
            )
            and float(r) > 0
        ]
        items.append(
            {
                "slug": hotel["slug"],
                "name": profile.get("name", hotel["name"]),
                "tagline": str(pub_settings.get("tagline") or ""),
                "city": profile.get("city", ""),
                "country": profile.get("country", ""),
                "currency": profile.get("currency", "AED"),
                "hero_photo_id": hero_photo_id,
                "min_rate": min(rates) if rates else None,
                "room_types_count": len(rt_docs),
                "modules": hotel["modules"],
            }
        )
    return items


async def resolve_published_hotel_by_slug(
    raw_db: AsyncDatabase, slug: str
) -> tuple[dict[str, Any], TenantDatabase, dict[str, Any]]:
    """Resolve an active AND published hotel strictly from URL slug, else 404."""
    hotel_doc = await get_hotel_by_slug(raw_db, slug)
    if hotel_doc is None or hotel_doc.get("status") != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotel not found")
    hotel = serialize_hotel(hotel_doc)
    tdb = tenant_db(raw_db, hotel["id"])
    pub_settings = await tdb["settings"].find_one({"key": "public_page"}) or {}
    if not pub_settings.get("published"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotel not found")
    return hotel, tdb, pub_settings


async def get_public_hotel_payload(raw_db: AsyncDatabase, slug: str) -> dict[str, Any]:
    """Return strictly public-safe hotel details for /public/hotels/{slug}."""
    hotel, tdb, pub_settings = await resolve_published_hotel_by_slug(raw_db, slug)
    profile = await get_hotel_profile(tdb, hotel["id"])

    photos = (
        await tdb["public_photos"]
        .find({}, sort=[("order", 1), ("created_at", 1)])
        .to_list(length=MAX_PUBLIC_GALLERY)
    )
    gallery = [
        {"id": str(p["_id"]), "order": int(p.get("order", idx))} for idx, p in enumerate(photos)
    ]

    room_types_docs = (
        await tdb["room_types"]
        .find({}, sort=[("nightly_rate", 1), ("rate_per_night", 1), ("name", 1)])
        .to_list(length=100)
    )
    room_types = [
        {
            "id": str(rt["_id"]),
            "name": rt.get("name", ""),
            "description": rt.get("description", ""),
            "capacity": int(rt.get("capacity") or 2),
            "bed": rt.get("bed_type", ""),
            "amenities": rt.get("amenities") or [],
            "rate_per_night": float(
                (
                    rt.get("nightly_rate")
                    if rt.get("nightly_rate") is not None
                    else rt.get("rate_per_night")
                )
                or 0
            ),
            "photos": [str(pid) for pid in (rt.get("photos") or [])],
        }
        for rt in room_types_docs
    ]

    restaurants_docs = await tdb["restaurants"].find({}, sort=[("name", 1)]).to_list(length=50)
    restaurants = [
        {
            "id": str(r["_id"]),
            "name": r.get("name", ""),
            "cuisine": r.get("cuisine", ""),
            "opening_hours": r.get("opening_hours") or {},
        }
        for r in restaurants_docs
    ]

    info_docs = (
        await tdb["hotel_info"]
        .find({"public": {"$ne": False}}, sort=[("title", 1)])
        .to_list(length=100)
    )
    info_entries = [
        {
            "id": str(entry["_id"]),
            "title": entry.get("title", ""),
            "text": entry.get("text", ""),
            "language": entry.get("language", "en"),
        }
        for entry in info_docs
    ]

    return {
        "slug": hotel["slug"],
        "name": profile.get("name", hotel["name"]),
        "tagline": str(pub_settings.get("tagline") or ""),
        "about": str(pub_settings.get("about") or ""),
        "address": profile.get("address", ""),
        "city": profile.get("city", ""),
        "country": profile.get("country", ""),
        "check_in_time": profile.get("check_in_time", "15:00"),
        "check_out_time": profile.get("check_out_time", "12:00"),
        "currency": profile.get("currency", "AED"),
        "languages": profile.get("languages") or ["en", "ar", "hi", "ru"],
        "hero_photo_id": pub_settings.get("hero_photo_id"),
        "gallery": gallery,
        "room_types": room_types,
        "restaurants": restaurants,
        "info_entries": info_entries,
        "modules": hotel["modules"],
    }


async def get_public_photo_bytes(
    raw_db: AsyncDatabase, photo_id: str, size: str = "large"
) -> tuple[bytes, str] | None:
    """Serve a public gallery photo or room-type photo ONLY if its owning hotel is active
    & published.
    """
    from bson.errors import InvalidId

    try:
        oid = ObjectId(photo_id)
    except InvalidId:
        return None

    # 1. Check 3-size public gallery photos
    pub_doc = await raw_db["public_photos"].find_one({"_id": oid})
    if pub_doc is not None:
        hotel_id = str(pub_doc.get("hotel_id") or "")
        if not await _is_hotel_published(raw_db, hotel_id):
            return None
        gridfs_ids = pub_doc.get("gridfs_ids") or {}
        target_id = gridfs_ids.get(size) or gridfs_ids.get("large") or gridfs_ids.get("medium")
        if not target_id:
            return None
        return (
            await tenant_db(raw_db, hotel_id)
            .gridfs_bucket("public_photos")
            .download_bytes(str(target_id))
        )

    # 2. Check room_photos GridFS files
    room_file = await raw_db["room_photos.files"].find_one({"_id": oid})
    if room_file is not None:
        hotel_id = str((room_file.get("metadata") or {}).get("hotel_id") or "")
        if not await _is_hotel_published(raw_db, hotel_id):
            return None
        return (
            await tenant_db(raw_db, hotel_id).gridfs_bucket("room_photos").download_bytes(photo_id)
        )

    return None


async def _is_hotel_published(raw_db: AsyncDatabase, hotel_id: str) -> bool:
    """Verify hotel is active and its public page is published."""
    if not hotel_id:
        return False
    try:
        hid = ObjectId(hotel_id)
    except Exception:
        return False
    hotel = await raw_db["hotels"].find_one({"_id": hid, "status": "active"})
    if hotel is None:
        return False
    settings_doc = await raw_db["settings"].find_one({"hotel_id": hotel_id, "key": "public_page"})
    return bool(settings_doc and settings_doc.get("published"))


async def create_public_lead(tdb: TenantDatabase, payload: dict[str, Any]) -> dict[str, Any]:
    """Store a public enquiry lead scoped strictly to the slug-resolved hotel."""
    now = datetime.now(UTC)
    doc = {
        "name": payload["name"].strip(),
        "email": payload["email"].strip().lower(),
        "phone": (payload.get("phone") or "").strip() or None,
        "message": payload["message"].strip(),
        "check_in": (payload.get("check_in") or "").strip() or None,
        "check_out": (payload.get("check_out") or "").strip() or None,
        "guests": payload.get("guests"),
        "consent": True,
        "status": "new",
        "notes": "",
        "created_at": now,
        "updated_at": now,
    }
    res = await tdb["public_leads"].insert_one(doc)
    return {"id": str(res.inserted_id), "ok": True}
