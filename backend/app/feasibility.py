"""Read-only feasibility check tools for Agent v1 (never mutate slots, stock, or rooms)."""

import re
from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase


def _to_minutes(time_str: str) -> int | None:
    """Parse HH:MM (24-hour) into minutes since midnight."""
    match = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", time_str)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        return None
    return hour * 60 + minute


def _normalize_time_str(time_str: str) -> str | None:
    """Normalize time string to HH:MM or return None if invalid."""
    mins = _to_minutes(time_str)
    if mins is None:
        return None
    return f"{mins // 60:02d}:{mins % 60:02d}"


def _match_restaurant(
    restaurants: list[dict[str, Any]],
    query: str,
) -> dict[str, Any] | None:
    """Match a restaurant by slug, name, or cuisine substring."""
    q = query.strip().lower()
    if not q or q == "any":
        return None
    for outlet in restaurants:
        haystack = f"{outlet['slug']} {outlet['name']} {outlet['cuisine']}".lower()
        if q in haystack or outlet["slug"] == q:
            return outlet
    return None


def _slot_capacity(slot: dict[str, Any]) -> int:
    return int(slot.get("seats_total", slot.get("capacity", 0)))


def _slot_booked(slot: dict[str, Any]) -> int:
    return int(slot.get("seats_booked", slot.get("booked", 0)))


def _slot_is_future(slot: dict[str, Any], now: datetime) -> bool:
    starts_at = slot.get("starts_at")
    if isinstance(starts_at, datetime):
        return starts_at.replace(tzinfo=UTC) >= now
    date_s = str(slot.get("date") or "")
    time_s = str(slot.get("time") or "")
    try:
        dt = datetime.fromisoformat(f"{date_s}T{time_s}:00").replace(tzinfo=UTC)
        return dt >= now
    except ValueError:
        return True


def _slot_is_open(slot: dict[str, Any]) -> bool:
    return not bool(slot.get("blocked", False))


async def check_restaurant_availability(
    db: AsyncDatabase,
    *,
    restaurant: str = "any",
    date: str,
    time: str,
    party_size: int = 2,
) -> dict[str, Any]:
    """Check dining slot availability and return up to 3 real alternatives."""
    now = datetime.now(UTC)
    req_time = _normalize_time_str(time)
    req_minutes = _to_minutes(req_time) if req_time else None
    safe_party = max(1, int(party_size))

    restaurants = [doc async for doc in db["restaurants"].find({})]
    date_slots = [doc async for doc in db["slots"].find({"date": date})]

    if not date_slots or req_time is None or req_minutes is None:
        return {
            "requested": {
                "available": False,
                "restaurant": restaurant,
                "time": req_time or time,
                "reason": "out_of_range",
            },
            "alternatives": [],
        }

    target_outlet = _match_restaurant(restaurants, restaurant)
    is_any = restaurant.strip().lower() in ("", "any")

    # Determine requested slot status.
    req_available = False
    req_reason = "closed"
    req_outlet_name = target_outlet["name"] if target_outlet else restaurant

    if is_any:
        matching_slots = [s for s in date_slots if s["time"] == req_time]
        if not matching_slots:
            req_reason = "closed"
        else:
            future_slots = [s for s in matching_slots if _slot_is_future(s, now)]
            if not future_slots:
                req_reason = "in_the_past"
            else:
                unblocked = [s for s in future_slots if _slot_is_open(s)]
                if not unblocked:
                    req_reason = "blocked"
                else:
                    open_match = next(
                        (
                            s
                            for s in unblocked
                            if (_slot_capacity(s) - _slot_booked(s)) >= safe_party
                        ),
                        None,
                    )
                    if open_match:
                        req_available = True
                        req_reason = "ok"
                        req_outlet_name = open_match["restaurant_name"]
                    else:
                        req_reason = "full"
    elif target_outlet is None:
        req_reason = "closed"
    else:
        exact = next(
            (
                s
                for s in date_slots
                if s["restaurant_slug"] == target_outlet["slug"] and s["time"] == req_time
            ),
            None,
        )
        max_party = int(target_outlet.get("max_party_size", target_outlet.get("capacity", 20)))
        if safe_party > max_party:
            req_reason = "capacity_exceeded"
        elif exact is None:
            req_reason = "closed"
        elif not _slot_is_open(exact):
            req_reason = "blocked"
        elif not _slot_is_future(exact, now):
            req_reason = "in_the_past"
        elif (_slot_capacity(exact) - _slot_booked(exact)) < safe_party:
            req_reason = "full"
        else:
            req_available = True
            req_reason = "ok"

    # Build up to 3 real alternatives (nearest in same restaurant first, then other outlets).
    eligible = [
        s
        for s in date_slots
        if _slot_is_open(s)
        and _slot_is_future(s, now)
        and (_slot_capacity(s) - _slot_booked(s)) >= safe_party
        and _to_minutes(s["time"]) is not None
    ]

    same_outlet_alts: list[tuple[int, dict[str, Any]]] = []
    other_outlet_alts: list[tuple[int, dict[str, Any]]] = []
    target_slug = target_outlet["slug"] if target_outlet else None

    for slot in eligible:
        slot_mins = _to_minutes(slot["time"]) or 0
        diff = abs(slot_mins - req_minutes)
        if target_slug and slot["restaurant_slug"] == target_slug:
            if slot["time"] != req_time:
                same_outlet_alts.append((diff, slot))
        elif slot["restaurant_name"] != req_outlet_name or not req_available:
            other_outlet_alts.append((diff, slot))

    same_outlet_alts.sort(key=lambda pair: pair[0])
    other_outlet_alts.sort(key=lambda pair: pair[0])

    ordered_alts = [pair[1] for pair in same_outlet_alts] + [pair[1] for pair in other_outlet_alts]
    alternatives = [
        {
            "restaurant": s["restaurant_name"],
            "time": s["time"],
            "seats_left": _slot_capacity(s) - _slot_booked(s),
        }
        for s in ordered_alts[:3]
    ]

    return {
        "requested": {
            "available": req_available,
            "restaurant": req_outlet_name,
            "time": req_time,
            "reason": req_reason,
        },
        "alternatives": alternatives,
    }


async def check_stock(
    db: AsyncDatabase,
    *,
    item: str,
    quantity: int = 1,
) -> dict[str, Any]:
    """Check inventory stock level and substitutes for a requested item (read-only)."""
    query = item.strip().lower()
    safe_qty = max(1, int(quantity))
    items = [doc async for doc in db["inventory"].find({})]

    # Match by name/sku/category, allowing simple plural/singular normalization.
    singular = query.rstrip("s") if len(query) > 3 else query
    matched: dict[str, Any] | None = None
    for doc in items:
        name_l = doc["name"].lower()
        sku_l = doc["sku"].lower()
        cat_l = doc["category"].lower()
        if query in name_l or singular in name_l or query == sku_l or query in cat_l:
            matched = doc
            break

    if matched is None:
        return {
            "item": item,
            "status": "out",
            "configured": False,
            "available": 0,
            "substitutes": [],
        }

    available = int(matched["stock"])
    min_threshold = int(matched.get("low_threshold", matched.get("min_threshold", 0)))
    if available <= 0:
        stock_status = "out"
    elif available < safe_qty or available <= min_threshold:
        stock_status = "low"
    else:
        stock_status = "ok"

    return {
        "item": matched["name"],
        "status": stock_status,
        "configured": True,
        "available": available,
        "substitutes": matched.get("substitutes", []),
    }


async def check_room_status(
    db: AsyncDatabase,
    *,
    room: str,
) -> dict[str, Any]:
    """Check room status and any open housekeeping/engineering tasks for the room."""
    room_num = room.strip()
    room_doc = await db["rooms"].find_one({"number": room_num})
    room_status = room_doc["status"] if room_doc else "unknown"

    cursor = (
        db["tasks"]
        .find(
            {
                "room": room_num,
                "department": {"$in": ["housekeeping", "engineering"]},
                "status": {"$in": ["open", "assigned", "acknowledged"]},
            }
        )
        .sort("created_at", -1)
    )

    open_tasks = [
        {
            "id": str(doc["_id"]),
            "title": doc["title"],
            "department": doc["department"],
            "status": doc["status"],
            "priority": doc["priority"],
        }
        async for doc in cursor
    ]

    return {
        "room": room_num,
        "status": room_status,
        "out_of_order_reason": room_doc.get("out_of_order_reason") if room_doc else None,
        "open_housekeeping_or_engineering_tasks": open_tasks,
    }


async def get_hotel_info(db: AsyncDatabase, *, topic: str) -> dict[str, Any]:
    """Read-only search over the hotel's info base (FAQs & policies)."""
    q = topic.strip().lower()
    if not q:
        return {"found": False, "entries": []}
    docs = [doc async for doc in db["hotel_info"].find({})]
    words = [w for w in re.findall(r"[a-z0-9\u0600-\u06ff]+", q) if len(w) >= 2]
    scored: list[tuple[int, dict[str, Any]]] = []
    for doc in docs:
        haystack = f"{doc.get('title', '')} {doc.get('text', '')}".lower()
        score = 3 if q in haystack else 0
        score += sum(1 for w in words if w in haystack)
        if score > 0:
            scored.append((score, doc))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    entries = [
        {
            "title": d.get("title", ""),
            "text": d.get("text", ""),
            "language": d.get("language", "en"),
        }
        for _, d in scored[:5]
    ]
    return {"found": len(entries) > 0, "entries": entries}
