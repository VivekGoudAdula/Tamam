"""Restart-safe background tracking, recovery, and staff simulation engine."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.db import db_manager
from app.task_service import (
    PRIORITY_ACK_MINUTES,
    PRIORITY_COMPLETE_MINUTES,
    compute_ack_due_at,
    compute_complete_due_at,
    get_sla_scale,
    record_audit_event,
    trigger_guest_confirmation,
)
from app.translation import translate_task_instruction

logger = logging.getLogger(__name__)
RECOVERY_INTERVAL_SECONDS = 10


def _current_utc_shift(now: datetime) -> str:
    """Return the active shift name (morning | evening | night) for UTC time."""
    hour = now.hour
    if 6 <= hour < 14:
        return "morning"
    if 14 <= hour < 22:
        return "evening"
    return "night"


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """Attach UTC tzinfo to naive datetimes returned by MongoDB if needed."""
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def _get_guest_language(db: AsyncDatabase, guest_id: str | None) -> str | None:
    """Look up a guest's reply_language for language-aware staff assignment."""
    if not guest_id:
        return None
    try:
        user_doc = await db["users"].find_one({"_id": ObjectId(guest_id)}, {"reply_language": 1, "email": 1})
    except Exception:
        return None
    if not user_doc:
        return None
    if user_doc.get("reply_language"):
        return str(user_doc["reply_language"])
    guest_doc = await db["guests"].find_one({"email": user_doc.get("email")}, {"reply_language": 1})
    return str(guest_doc["reply_language"]) if guest_doc and guest_doc.get("reply_language") else None


async def _pick_on_shift_staff(
    db: AsyncDatabase,
    department: str,
    now: datetime,
    *,
    exclude_ids: set[str],
    preferred_language: str | None = None,
) -> dict[str, Any] | None:
    """Pick the on-shift staff member in department with fewest open tasks (preferring language)."""
    today_iso = now.date().isoformat()
    shift_name = _current_utc_shift(now)

    shift_cursor = db["shifts"].find(
        {"date": today_iso, "shift": shift_name, "department": department}
    )
    on_shift_emails = [doc["staff_email"] async for doc in shift_cursor]
    if not on_shift_emails:
        return None

    staff_cursor = db["staff"].find({"email": {"$in": on_shift_emails}, "department": department})
    candidates = [doc async for doc in staff_cursor if str(doc["_id"]) not in exclude_ids]
    if not candidates:
        return None

    counts: dict[str, int] = {}
    for member in candidates:
        sid = str(member["_id"])
        counts[sid] = await db["tasks"].count_documents(
            {"assigned_to": sid, "status": {"$in": ["open", "assigned", "acknowledged"]}}
        )

    def sort_key(member: dict[str, Any]) -> tuple[int, int, str]:
        sid = str(member["_id"])
        lang_match = 0 if preferred_language and preferred_language in member.get("languages", []) else 1
        return (lang_match, counts[sid], member["name"])

    candidates.sort(key=sort_key)
    return candidates[0]


async def _escalate_task(
    db: AsyncDatabase,
    task_doc: dict[str, Any],
    now: datetime,
    reason: str,
) -> None:
    """Atomically mark a task escalated and create a manager alert + audit event."""
    updated = await db["tasks"].find_one_and_update(
        {"_id": task_doc["_id"], "escalated": {"$ne": True}},
        {"$set": {"escalated": True}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        return

    task_id = str(task_doc["_id"])
    await db["alerts"].insert_one(
        {
            "type": "escalation",
            "room": task_doc.get("room") or "—",
            "guest_id": task_doc.get("guest_id") or "",
            "guest_name": task_doc.get("assigned_to_name") or "Unassigned",
            "summary": f"{task_doc['title']} — {reason}",
            "task_id": task_id,
            "acknowledged": False,
            "acknowledged_by": None,
            "acknowledged_at": None,
            "created_at": now,
        }
    )
    await record_audit_event(
        db,
        actor_id="tamam-recovery",
        actor_role="agent",
        actor_type="agent",
        action="task.escalated",
        task_id=task_id,
        status_before=task_doc["status"],
        status_after=task_doc["status"],
        note=reason,
    )


async def _process_open_tasks(db: AsyncDatabase, now: datetime, sla_scale: float) -> None:
    """Rule 1: Auto-assign unassigned open tasks to on-shift staff (or escalate if none)."""
    cursor = db["tasks"].find({"status": "open", "assigned_to": None, "escalated": {"$ne": True}})
    async for task_doc in cursor:
        pref_lang = await _get_guest_language(db, task_doc.get("guest_id"))
        candidate = await _pick_on_shift_staff(
            db,
            task_doc["department"],
            now,
            exclude_ids=set(),
            preferred_language=pref_lang,
        )
        if candidate is None:
            await _escalate_task(
                db,
                task_doc,
                now,
                f"No on-shift staff available in {task_doc['department']}",
            )
            continue

        staff_id = str(candidate["_id"])
        ack_due = compute_ack_due_at(now, task_doc["priority"], sla_scale)
        instruction = await translate_task_instruction(db, task_doc, candidate)
        updated = await db["tasks"].find_one_and_update(
            {"_id": task_doc["_id"], "status": "open", "assigned_to": None},
            {
                "$set": {
                    "status": "assigned",
                    "assigned_to": staff_id,
                    "assigned_to_name": candidate["name"],
                    "assigned_at": now,
                    "ack_due_at": ack_due,
                    "ack_reminded": False,
                    "instruction": instruction,
                },
                "$push": {
                    "assignee_history": {
                        "staff_id": staff_id,
                        "staff_name": candidate["name"],
                        "assigned_at": now.isoformat(),
                    }
                },
            },
            return_document=ReturnDocument.AFTER,
        )
        if updated is not None:
            await record_audit_event(
                db,
                actor_id="tamam-recovery",
                actor_role="agent",
                actor_type="agent",
                action="task.assigned",
                task_id=str(task_doc["_id"]),
                status_before="open",
                status_after="assigned",
                note=f"Auto-assigned to {candidate['name']} (on shift, fewest open tasks)",
            )


async def _process_assigned_tasks(db: AsyncDatabase, now: datetime, sla_scale: float) -> None:
    """Rules 2 & 3: Send ack reminder #1, reassign past SLA+50%, escalate after 2 reassigns."""
    cursor = db["tasks"].find({"status": "assigned", "escalated": {"$ne": True}})
    async for task_doc in cursor:
        ack_due = _ensure_utc(task_doc.get("ack_due_at"))
        if ack_due is None:
            continue

        task_id = str(task_doc["_id"])
        ack_sla_sec = PRIORITY_ACK_MINUTES[task_doc["priority"]] * 60 * sla_scale
        reassign_at = ack_due + timedelta(seconds=0.5 * ack_sla_sec)

        if not task_doc.get("ack_reminded") and now >= ack_due:
            updated = await db["tasks"].find_one_and_update(
                {"_id": task_doc["_id"], "status": "assigned", "ack_reminded": {"$ne": True}},
                {"$set": {"ack_reminded": True}, "$inc": {"reminders": 1}},
                return_document=ReturnDocument.AFTER,
            )
            if updated is not None:
                await record_audit_event(
                    db,
                    actor_id="tamam-recovery",
                    actor_role="agent",
                    actor_type="agent",
                    action="task.reminded",
                    task_id=task_id,
                    status_before="assigned",
                    status_after="assigned",
                    note=f"Ack deadline reached; reminder #1 sent to {task_doc.get('assigned_to_name')}",
                )
            continue

        if task_doc.get("ack_reminded") and now >= reassign_at:
            reassign_count = int(task_doc.get("reassign_count", 0))
            if reassign_count >= 2:
                await _escalate_task(
                    db,
                    task_doc,
                    now,
                    "Escalated after 2 reassignments without acknowledgement",
                )
                continue

            past_ids = {
                entry["staff_id"]
                for entry in task_doc.get("assignee_history", [])
                if isinstance(entry, dict) and entry.get("staff_id")
            }
            if task_doc.get("assigned_to"):
                past_ids.add(task_doc["assigned_to"])

            pref_lang = await _get_guest_language(db, task_doc.get("guest_id"))
            next_staff = await _pick_on_shift_staff(
                db,
                task_doc["department"],
                now,
                exclude_ids=past_ids,
                preferred_language=pref_lang,
            )
            if next_staff is None:
                await _escalate_task(
                    db,
                    task_doc,
                    now,
                    "No remaining on-shift staff available to reassign",
                )
                continue

            next_id = str(next_staff["_id"])
            next_due = compute_ack_due_at(now, task_doc["priority"], sla_scale)
            instruction = await translate_task_instruction(db, task_doc, next_staff)
            updated = await db["tasks"].find_one_and_update(
                {
                    "_id": task_doc["_id"],
                    "status": "assigned",
                    "reassign_count": reassign_count,
                },
                {
                    "$set": {
                        "assigned_to": next_id,
                        "assigned_to_name": next_staff["name"],
                        "assigned_at": now,
                        "ack_due_at": next_due,
                        "ack_reminded": False,
                        "instruction": instruction,
                    },
                    "$inc": {"reassign_count": 1},
                    "$push": {
                        "assignee_history": {
                            "staff_id": next_id,
                            "staff_name": next_staff["name"],
                            "assigned_at": now.isoformat(),
                        }
                    },
                },
                return_document=ReturnDocument.AFTER,
            )
            if updated is not None:
                await record_audit_event(
                    db,
                    actor_id="tamam-recovery",
                    actor_role="agent",
                    actor_type="agent",
                    action="task.reassigned",
                    task_id=task_id,
                    status_before="assigned",
                    status_after="assigned",
                    note=(
                        f"Reassigned from {task_doc.get('assigned_to_name')} to {next_staff['name']} "
                        "(ack SLA + 50% exceeded)"
                    ),
                )


async def _process_acknowledged_tasks(db: AsyncDatabase, now: datetime, sla_scale: float) -> None:
    """Rule 4: Send 1 completion reminder, then escalate (never reassign acknowledged tasks)."""
    cursor = db["tasks"].find({"status": "acknowledged", "escalated": {"$ne": True}})
    async for task_doc in cursor:
        complete_due = _ensure_utc(task_doc.get("complete_due_at"))
        if complete_due is None:
            continue

        task_id = str(task_doc["_id"])
        complete_sla_sec = PRIORITY_COMPLETE_MINUTES[task_doc["priority"]] * 60 * sla_scale
        escalate_at = complete_due + timedelta(seconds=0.5 * complete_sla_sec)

        if not task_doc.get("complete_reminded") and now >= complete_due:
            updated = await db["tasks"].find_one_and_update(
                {"_id": task_doc["_id"], "status": "acknowledged", "complete_reminded": {"$ne": True}},
                {"$set": {"complete_reminded": True}, "$inc": {"reminders": 1}},
                return_document=ReturnDocument.AFTER,
            )
            if updated is not None:
                await record_audit_event(
                    db,
                    actor_id="tamam-recovery",
                    actor_role="agent",
                    actor_type="agent",
                    action="task.reminded",
                    task_id=task_id,
                    status_before="acknowledged",
                    status_after="acknowledged",
                    note=f"Completion deadline reached; reminder sent to {task_doc.get('assigned_to_name')}",
                )
            continue

        if task_doc.get("complete_reminded") and now >= escalate_at:
            await _escalate_task(
                db,
                task_doc,
                now,
                "Completion SLA + 50% exceeded; escalated to duty manager",
            )


async def _process_simulated_staff(db: AsyncDatabase, now: datetime, sla_scale: float) -> None:
    """Rule 7: Run simulated staff behaviors (normal, silent, stuck, false_completion)."""
    staff_cursor = db["staff"].find({"sim_behavior": {"$nin": ["off", None]}})
    sim_map: dict[str, dict[str, Any]] = {}
    async for s in staff_cursor:
        sim_map[str(s["_id"])] = s

    if not sim_map:
        return

    task_cursor = db["tasks"].find(
        {"assigned_to": {"$in": list(sim_map.keys())}, "status": {"$in": ["assigned", "acknowledged"]}}
    )
    async for task_doc in task_cursor:
        staff_doc = sim_map.get(task_doc.get("assigned_to") or "")
        if not staff_doc:
            continue
        behavior = staff_doc.get("sim_behavior", "off")
        task_id = str(task_doc["_id"])
        staff_id = str(staff_doc["_id"])

        if behavior == "silent":
            continue

        if task_doc["status"] == "assigned":
            assigned_at = _ensure_utc(task_doc.get("assigned_at")) or _ensure_utc(task_doc["created_at"])
            if assigned_at is None:
                continue

            if behavior == "false_completion" and now >= assigned_at + timedelta(seconds=3 * sla_scale):
                updated = await db["tasks"].find_one_and_update(
                    {"_id": task_doc["_id"], "status": "assigned"},
                    {
                        "$set": {
                            "status": "completed",
                            "completed_at": now,
                            "note": "Marked complete immediately (simulated false completion)",
                        }
                    },
                    return_document=ReturnDocument.AFTER,
                )
                if updated is not None:
                    await record_audit_event(
                        db,
                        actor_id=staff_id,
                        actor_role="staff",
                        actor_type="simulated_staff",
                        action="task.completed",
                        task_id=task_id,
                        status_before="assigned",
                        status_after="completed",
                        note=f"Simulated false_completion by {staff_doc['name']}",
                    )
                    await trigger_guest_confirmation(db, updated, now, sla_scale)
            elif behavior in {"normal", "stuck"} and now >= assigned_at + timedelta(seconds=20 * sla_scale):
                complete_due = compute_complete_due_at(now, task_doc["priority"], sla_scale)
                updated = await db["tasks"].find_one_and_update(
                    {"_id": task_doc["_id"], "status": "assigned"},
                    {
                        "$set": {
                            "status": "acknowledged",
                            "acknowledged_at": now,
                            "complete_due_at": complete_due,
                            "complete_reminded": False,
                        }
                    },
                    return_document=ReturnDocument.AFTER,
                )
                if updated is not None:
                    await record_audit_event(
                        db,
                        actor_id=staff_id,
                        actor_role="staff",
                        actor_type="simulated_staff",
                        action="task.acknowledged",
                        task_id=task_id,
                        status_before="assigned",
                        status_after="acknowledged",
                        note=f"Simulated acknowledge ({behavior}) by {staff_doc['name']}",
                    )

        elif task_doc["status"] == "acknowledged" and behavior == "normal":
            ack_at = _ensure_utc(task_doc.get("acknowledged_at"))
            if ack_at and now >= ack_at + timedelta(seconds=60 * sla_scale):
                updated = await db["tasks"].find_one_and_update(
                    {"_id": task_doc["_id"], "status": "acknowledged"},
                    {
                        "$set": {
                            "status": "completed",
                            "completed_at": now,
                            "note": "Completed by simulated staff",
                        }
                    },
                    return_document=ReturnDocument.AFTER,
                )
                if updated is not None:
                    await record_audit_event(
                        db,
                        actor_id=staff_id,
                        actor_role="staff",
                        actor_type="simulated_staff",
                        action="task.completed",
                        task_id=task_id,
                        status_before="acknowledged",
                        status_after="completed",
                        note=f"Simulated completion by {staff_doc['name']}",
                    )
                    await trigger_guest_confirmation(db, updated, now, sla_scale)


async def _process_unconfirmed_tasks(db: AsyncDatabase, now: datetime) -> None:
    """Mark pending guest verifications as unconfirmed after 10 min x sla_scale."""
    cursor = db["tasks"].find(
        {
            "status": "completed",
            "verification": "pending",
            "verification_due_at": {"$lte": now},
        }
    )
    async for task_doc in cursor:
        updated = await db["tasks"].find_one_and_update(
            {"_id": task_doc["_id"], "verification": "pending"},
            {"$set": {"verification": "unconfirmed", "verification_due_at": None}},
            return_document=ReturnDocument.AFTER,
        )
        if updated is not None:
            await record_audit_event(
                db,
                actor_id="tamam-recovery",
                actor_role="agent",
                actor_type="agent",
                action="task.unconfirmed",
                task_id=str(task_doc["_id"]),
                status_before="completed",
                status_after="completed",
                note="No guest reply within 10 min x sla_scale",
            )


async def run_recovery_tick(db: AsyncDatabase) -> None:
    """Execute one deterministic tracking, recovery, and simulation cycle."""
    now = datetime.now(UTC)
    sla_scale = await get_sla_scale(db)
    await _process_open_tasks(db, now, sla_scale)
    await _process_simulated_staff(db, now, sla_scale)
    await _process_assigned_tasks(db, now, sla_scale)
    await _process_acknowledged_tasks(db, now, sla_scale)
    await _process_unconfirmed_tasks(db, now)


async def recovery_worker_loop() -> None:
    """Background asyncio loop ticking every 10 seconds."""
    while True:
        try:
            if await db_manager.ping():
                db = db_manager.get_database()
                await run_recovery_tick(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Recovery worker tick failed")
        await asyncio.sleep(RECOVERY_INTERVAL_SECONDS)
