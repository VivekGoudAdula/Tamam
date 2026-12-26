"""Shared staff availability, capacity, shift matching, and deactivation reassignment helpers."""

from datetime import UTC, datetime
from typing import Any, Literal

from pymongo.asynchronous.database import AsyncDatabase

from app.task_service import record_audit_event
from app.translation import translate_task_instruction

AvailabilityStatus = Literal["off_shift", "available", "busy", "on_break"]

DEFAULT_CAPACITY = 2
DEPARTMENTS = ("front_desk", "housekeeping", "engineering", "fnb", "security")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def current_shift_name(now: datetime) -> str:
    """Return the active shift name ('morning', 'evening', 'night') for a UTC timestamp."""
    hour = now.hour
    if 6 <= hour < 14:
        return "morning"
    if 14 <= hour < 22:
        return "evening"
    return "night"


async def get_department_capacities(db: Any) -> dict[str, int]:
    """Return per-department active task capacity per person (default 2)."""
    doc = await db["settings"].find_one({"key": "department_capacities"})
    if doc is None:
        doc = await db["settings"].find_one({"_id": "department_capacities"})
    raw = doc.get("capacities", {}) if doc else {}
    return {dept: max(1, int(raw.get(dept, DEFAULT_CAPACITY))) for dept in DEPARTMENTS}


def is_staff_scheduled_now(
    staff_doc: dict[str, Any],
    one_off_emails: set[str],
    now: datetime,
) -> bool:
    "Return True if the staff member has a one-off shift or weekly pattern for the current slot."
    if staff_doc.get("email") in one_off_emails:
        return True
    weekly = staff_doc.get("weekly_shifts") or {}
    day_key = WEEKDAYS[now.weekday()]
    shift_name = current_shift_name(now)
    day_shifts = weekly.get(day_key) or []
    return shift_name in day_shifts


def compute_staff_availability(
    staff_doc: dict[str, Any],
    *,
    active_tasks: int,
    capacity: int,
    on_shift_scheduled: bool,
) -> AvailabilityStatus:
    """Compute live availability from active status, shift schedule, toggle, and active tasks."""
    if staff_doc.get("active") is False:
        return "off_shift"

    toggle = staff_doc.get("shift_toggle")
    if toggle == "ended":
        return "off_shift"
    if toggle == "on_break":
        return "on_break"

    if toggle == "started" or (toggle is None and on_shift_scheduled):
        return "busy" if active_tasks >= capacity else "available"

    return "off_shift"


async def get_active_task_counts(db: AsyncDatabase) -> dict[str, int]:
    """Count open/assigned/acknowledged tasks grouped by assigned_to staff ID."""
    pipeline = [
        {
            "$match": {
                "status": {"$in": ["open", "assigned", "acknowledged"]},
                "assigned_to": {"$ne": None},
            }
        },
        {"$group": {"_id": "$assigned_to", "count": {"$sum": 1}}},
    ]
    counts: dict[str, int] = {}
    async for row in await db["tasks"].aggregate(pipeline):
        if row.get("_id"):
            counts[str(row["_id"])] = int(row["count"])
    return counts


async def pick_available_staff(
    db: AsyncDatabase,
    department: str,
    now: datetime,
    *,
    exclude_ids: set[str] | None = None,
    preferred_language: str | None = None,
    allow_busy_fallback: bool = True,
) -> dict[str, Any] | None:
    "Pick the best active, on-shift staff member in department respecting availability & capacity."
    excluded = exclude_ids or set()
    today_iso = now.date().isoformat()
    shift_name = current_shift_name(now)

    shift_cursor = db["shifts"].find(
        {"date": today_iso, "shift": shift_name, "department": department}
    )
    one_off_emails = {doc["staff_email"] async for doc in shift_cursor}

    capacities = await get_department_capacities(db)
    dept_cap = capacities.get(department, DEFAULT_CAPACITY)
    counts = await get_active_task_counts(db)

    staff_cursor = db["staff"].find({"department": department, "active": {"$ne": False}})
    eligible: list[tuple[int, int, int, str, dict[str, Any]]] = []

    async for member in staff_cursor:
        sid = str(member["_id"])
        if sid in excluded:
            continue
        scheduled = is_staff_scheduled_now(member, one_off_emails, now)
        active_count = counts.get(sid, 0)
        avail = compute_staff_availability(
            member,
            active_tasks=active_count,
            capacity=dept_cap,
            on_shift_scheduled=scheduled,
        )
        if avail in {"off_shift", "on_break"}:
            continue
        if avail == "busy" and not allow_busy_fallback:
            continue

        busy_rank = 0 if avail == "available" else 1
        lang_rank = (
            0 if preferred_language and preferred_language in member.get("languages", []) else 1
        )
        eligible.append((busy_rank, lang_rank, active_count, member.get("name", ""), member))

    if not eligible:
        return None
    eligible.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return eligible[0][4]


async def get_last_assigned_times(db: AsyncDatabase) -> dict[str, datetime]:
    """Return the most recent assigned_at (or created_at) timestamp per staff ID."""
    pipeline = [
        {"$match": {"assigned_to": {"$ne": None}}},
        {
            "$group": {
                "_id": "$assigned_to",
                "last_ts": {"$max": {"$ifNull": ["$assigned_at", "$created_at"]}},
            }
        },
    ]
    result: dict[str, datetime] = {}
    async for row in await db["tasks"].aggregate(pipeline):
        ts = row.get("last_ts")
        if row.get("_id") and isinstance(ts, datetime):
            result[str(row["_id"])] = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts
    return result


async def pick_ranked_staff_v2(
    db: AsyncDatabase,
    department: str,
    now: datetime,
    *,
    priority: str = "normal",
    exclude_ids: set[str] | None = None,
    preferred_language: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Rank available staff by fewest active tasks then longest idle; urgent may use busy staff."""
    excluded = exclude_ids or set()
    today_iso = now.date().isoformat()
    shift_name = current_shift_name(now)

    shift_cursor = db["shifts"].find(
        {"date": today_iso, "shift": shift_name, "department": department}
    )
    one_off_emails = {doc["staff_email"] async for doc in shift_cursor}

    capacities = await get_department_capacities(db)
    dept_cap = capacities.get(department, DEFAULT_CAPACITY)
    counts = await get_active_task_counts(db)
    last_assigned = await get_last_assigned_times(db)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)

    available_pool: list[tuple[int, datetime, int, str, dict[str, Any], dict[str, Any]]] = []
    busy_pool: list[tuple[int, datetime, int, str, dict[str, Any], dict[str, Any]]] = []

    staff_cursor = db["staff"].find({"department": department, "active": {"$ne": False}})
    async for member in staff_cursor:
        sid = str(member["_id"])
        if sid in excluded:
            continue
        scheduled = is_staff_scheduled_now(member, one_off_emails, now)
        active_count = counts.get(sid, 0)
        avail = compute_staff_availability(
            member,
            active_tasks=active_count,
            capacity=dept_cap,
            on_shift_scheduled=scheduled,
        )
        if avail in {"off_shift", "on_break"}:
            continue

        last_ts = last_assigned.get(sid, epoch)
        idle_minutes = (
            int(max(0, (now - last_ts).total_seconds() // 60)) if last_ts != epoch else None
        )
        lang_rank = (
            0 if preferred_language and preferred_language in member.get("languages", []) else 1
        )
        meta = {
            "availability": avail,
            "active_tasks": active_count,
            "capacity": dept_cap,
            "idle_minutes": idle_minutes,
            "assigned_while_busy": avail == "busy",
            "language_match": lang_rank == 0,
            "priority": priority,
        }
        entry = (active_count, last_ts, lang_rank, member.get("name", ""), member, meta)
        if avail == "available":
            available_pool.append(entry)
        elif avail == "busy" and priority == "urgent":
            busy_pool.append(entry)

    pool = available_pool if available_pool else busy_pool
    if not pool:
        return None
    pool.sort(key=lambda item: (item[0], item[2], item[1], item[3]))
    chosen = pool[0]
    return chosen[4], chosen[5]


async def reassign_tasks_for_deactivated_staff(
    db: AsyncDatabase,
    staff_doc: dict[str, Any],
    *,
    actor_id: str,
    actor_role: str,
) -> int:
    """Reassign open/assigned/acknowledged tasks when a staff member is deactivated."""
    staff_id = str(staff_doc["_id"])
    now = datetime.now(UTC)
    reassigned = 0

    cursor = db["tasks"].find(
        {"assigned_to": staff_id, "status": {"$in": ["assigned", "acknowledged"]}}
    )
    async for task_doc in cursor:
        next_staff = await pick_available_staff(
            db,
            task_doc["department"],
            now,
            exclude_ids={staff_id},
            allow_busy_fallback=True,
        )
        if next_staff is not None:
            next_id = str(next_staff["_id"])
            instruction = await translate_task_instruction(db, task_doc, next_staff)
            history = list(task_doc.get("assignee_history") or [])
            history.append(
                {
                    "staff_id": next_id,
                    "staff_name": next_staff["name"],
                    "assigned_at": now.isoformat(),
                }
            )
            await db["tasks"].update_one(
                {"_id": task_doc["_id"]},
                {
                    "$set": {
                        "status": "assigned",
                        "assigned_to": next_id,
                        "assigned_to_name": next_staff["name"],
                        "instruction": instruction,
                        "assignee_history": history,
                    },
                    "$inc": {"reassign_count": 1},
                },
            )
            await record_audit_event(
                db,
                actor_id=actor_id,
                actor_role=actor_role,
                actor_type="user",
                action="task.reassigned",
                task_id=str(task_doc["_id"]),
                status_before=task_doc["status"],
                status_after="assigned",
                note=f"Reassigned from deactivated {staff_doc['name']} to {next_staff['name']}",
            )
        else:
            await db["tasks"].update_one(
                {"_id": task_doc["_id"]},
                {"$set": {"status": "open", "assigned_to": None, "assigned_to_name": None}},
            )
            await record_audit_event(
                db,
                actor_id=actor_id,
                actor_role=actor_role,
                actor_type="user",
                action="task.unassigned",
                task_id=str(task_doc["_id"]),
                status_before=task_doc["status"],
                status_after="open",
                note=(
                    "Unassigned after "
                    f"{staff_doc['name']}"
                    " was deactivated (no active peer available)"
                ),
            )
        reassigned += 1

    return reassigned
