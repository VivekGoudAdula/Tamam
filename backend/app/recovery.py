"""Restart-safe background tracking, recovery, and staff simulation engine."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import AutoReconnect, ServerSelectionTimeoutError

from app.booking_service import expire_stale_holds
from app.db import db_manager
from app.notifications import notify_staff
from app.platform import list_active_hotels
from app.staff_service import pick_available_staff, pick_ranked_staff_v2
from app.task_service import (
    PRIORITY_ACK_MINUTES,
    PRIORITY_COMPLETE_MINUTES,
    apply_task_completion_side_effects,
    compute_ack_due_at,
    compute_complete_due_at,
    get_sla_scale,
    record_audit_event,
    trigger_guest_confirmation,
)
from app.tenant import TenantDatabase, current_hotel_id, tenant_db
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
        stay = await db["reservations"].find_one({"_id": ObjectId(guest_id)}, {"reply_language": 1})
        if stay and stay.get("reply_language"):
            return str(stay["reply_language"])
        user_doc = await db["users"].find_one(
            {"_id": ObjectId(guest_id)}, {"reply_language": 1, "email": 1}
        )
    except Exception:
        return None
    if not user_doc:
        return None
    if user_doc.get("reply_language"):
        return str(user_doc["reply_language"])
    guest_doc = await db["guests"].find_one({"email": user_doc.get("email")}, {"reply_language": 1})
    return (
        str(guest_doc["reply_language"]) if guest_doc and guest_doc.get("reply_language") else None
    )


async def _pick_on_shift_staff(
    db: AsyncDatabase,
    department: str,
    now: datetime,
    *,
    exclude_ids: set[str],
    preferred_language: str | None = None,
) -> dict[str, Any] | None:
    """Pick the best active, available on-shift staff member in department."""
    return await pick_available_staff(
        db,
        department,
        now,
        exclude_ids=exclude_ids,
        preferred_language=preferred_language,
        allow_busy_fallback=True,
    )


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
    if task_doc.get("assigned_to"):
        await notify_staff(
            db,
            str(task_doc["assigned_to"]),
            kind="escalation",
            title=f"Escalated · Room {task_doc.get('room') or '—'}",
            body=f"{task_doc.get('title', 'Task')}: {reason}",
            task_id=task_id,
        )


def _format_ranking_note(staff_name: str, meta: dict[str, Any]) -> str:
    """Format ranking inputs into an audit-log explanation string."""
    idle = f"{meta['idle_minutes']}m" if meta.get("idle_minutes") is not None else "never_assigned"
    return (
        f"Auto-assigned to {staff_name} ("
        f"availability={meta['availability']}, "
        f"active_tasks={meta['active_tasks']}/{meta['capacity']}, "
        f"language_match={meta['language_match']}, "
        f"idle={idle}, "
        f"priority={meta['priority']})"
    )


async def _notify_supervisor_urgent_busy(
    db: AsyncDatabase,
    task_doc: dict[str, Any],
    assignee_name: str,
    now: datetime,
) -> None:
    """Create a supervisor/manager alert and audit event when urgent task goes to busy staff."""
    supervisor = await db["staff"].find_one(
        {
            "department": task_doc["department"],
            "role": "supervisor",
            "active": {"$ne": False},
        }
    )
    target_label = supervisor["name"] if supervisor else "Duty Manager"
    summary = (
        f"Urgent {task_doc['department']} task '{task_doc['title']}' assigned to busy staff "
        f"{assignee_name} (notified {target_label})."
    )
    await db["alerts"].insert_one(
        {
            "type": "urgent_at_capacity",
            "task_id": str(task_doc["_id"]),
            "room": task_doc.get("room") or "—",
            "guest_name": target_label,
            "summary": summary,
            "acknowledged": False,
            "created_at": now,
        }
    )
    await record_audit_event(
        db,
        actor_id="tamam-recovery",
        actor_role="agent",
        actor_type="agent",
        action="task.supervisor_notified",
        task_id=str(task_doc["_id"]),
        status_before="assigned",
        status_after="assigned",
        note=summary,
    )


async def _process_open_tasks(db: AsyncDatabase, now: datetime, sla_scale: float) -> None:
    "Rule 1 (v2): Assign available staff ranked by load & idle; queue if none; escalate past SLA."
    cursor = db["tasks"].find({"status": {"$in": ["open", "queued"]}, "assigned_to": None})
    async for task_doc in cursor:
        task_id = str(task_doc["_id"])
        pref_lang = await _get_guest_language(db, task_doc.get("guest_id"))
        picked = await pick_ranked_staff_v2(
            db,
            task_doc["department"],
            now,
            priority=task_doc.get("priority", "normal"),
            exclude_ids=set(),
            preferred_language=pref_lang,
        )
        if picked is None:
            if task_doc["status"] == "open":
                queued_doc = await db["tasks"].find_one_and_update(
                    {"_id": task_doc["_id"], "status": "open", "assigned_to": None},
                    {"$set": {"status": "queued"}},
                    return_document=ReturnDocument.AFTER,
                )
                if queued_doc is not None:
                    await record_audit_event(
                        db,
                        actor_id="tamam-recovery",
                        actor_role="agent",
                        actor_type="agent",
                        action="task.queued",
                        task_id=task_id,
                        status_before="open",
                        status_after="queued",
                        note=(
                            "Queued: no available staff in "
                            f"{task_doc['department']}"
                            " (off-shift or at capacity)"
                        ),
                    )
            else:
                ack_due = _ensure_utc(task_doc.get("ack_due_at"))
                if ack_due is not None and now >= ack_due:
                    await _escalate_task(
                        db,
                        task_doc,
                        now,
                        f"Queued past SLA without available staff in {task_doc['department']}",
                    )
            continue

        candidate, meta = picked
        staff_id = str(candidate["_id"])
        ack_due = compute_ack_due_at(now, task_doc["priority"], sla_scale)
        instruction = await translate_task_instruction(db, task_doc, candidate)
        prev_status = task_doc["status"]
        updated = await db["tasks"].find_one_and_update(
            {"_id": task_doc["_id"], "status": prev_status, "assigned_to": None},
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
                task_id=task_id,
                status_before=prev_status,
                status_after="assigned",
                note=_format_ranking_note(candidate["name"], meta),
            )
            if meta.get("assigned_while_busy"):
                await _notify_supervisor_urgent_busy(db, updated, candidate["name"], now)
            await notify_staff(
                db,
                staff_id,
                kind="new_task",
                title=f"New {task_doc['priority']} task · Room {task_doc.get('room') or '—'}",
                body=task_doc.get("title", "New task assigned"),
                task_id=task_id,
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
                    note=(
                        "Ack deadline reached; reminder #1 sent to "
                        f"{task_doc.get('assigned_to_name')}"
                    ),
                )
                await notify_staff(
                    db,
                    task_doc.get("assigned_to"),
                    kind="reminder",
                    title=f"Reminder · Room {task_doc.get('room') or '—'}",
                    body=f"Please acknowledge: {task_doc.get('title', 'Task')}",
                    task_id=task_id,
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
            picked = await pick_ranked_staff_v2(
                db,
                task_doc["department"],
                now,
                priority=task_doc.get("priority", "normal"),
                exclude_ids=past_ids,
                preferred_language=pref_lang,
            )
            if picked is None:
                await _escalate_task(
                    db,
                    task_doc,
                    now,
                    "No remaining available staff to reassign",
                )
                continue

            next_staff, meta = picked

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
                        "Reassigned from "
                        f"{task_doc.get('assigned_to_name')}"
                        " to "
                        f"{next_staff['name']}"
                        " (ack SLA + 50% exceeded; availability="
                        f"{meta['availability']}"
                        ", active_tasks="
                        f"{meta['active_tasks']}"
                        "/"
                        f"{meta['capacity']}"
                        ")"
                    ),
                )
                await notify_staff(
                    db,
                    next_id,
                    kind="new_task",
                    title=f"Reassigned · Room {task_doc.get('room') or '—'}",
                    body=task_doc.get("title", "Task reassigned to you"),
                    task_id=task_id,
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
                {
                    "_id": task_doc["_id"],
                    "status": "acknowledged",
                    "complete_reminded": {"$ne": True},
                },
                {
                    "$set": {"complete_reminded": True, "sla_flagged": True},
                    "$inc": {"reminders": 1},
                },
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
                    note=(
                        "Completion deadline reached; reminder sent to "
                        f"{task_doc.get('assigned_to_name')}"
                        " (SLA flagged)"
                    ),
                )
                await notify_staff(
                    db,
                    task_doc.get("assigned_to"),
                    kind="reminder",
                    title=f"Completion SLA overdue · Room {task_doc.get('room') or '—'}",
                    body=f"Please complete or update: {task_doc.get('title', 'Task')}",
                    task_id=task_id,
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
        {
            "assigned_to": {"$in": list(sim_map.keys())},
            "status": {"$in": ["assigned", "acknowledged"]},
        }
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
            assigned_at = _ensure_utc(task_doc.get("assigned_at")) or _ensure_utc(
                task_doc["created_at"]
            )
            if assigned_at is None:
                continue

            if behavior == "false_completion" and now >= assigned_at + timedelta(
                seconds=3 * sla_scale
            ):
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
            elif behavior in {"normal", "stuck"} and now >= assigned_at + timedelta(
                seconds=20 * sla_scale
            ):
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
                    await apply_task_completion_side_effects(
                        db,
                        updated,
                        actor_id=staff_id,
                        actor_role="staff",
                        actor_type="simulated_staff",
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


async def run_recovery_tick(db: TenantDatabase) -> None:
    """Execute one deterministic tracking, recovery, and simulation cycle for one hotel."""
    now = datetime.now(UTC)
    sla_scale = await get_sla_scale(db)
    await _process_open_tasks(db, now, sla_scale)
    await _process_simulated_staff(db, now, sla_scale)
    await _process_assigned_tasks(db, now, sla_scale)
    await _process_acknowledged_tasks(db, now, sla_scale)
    await _process_unconfirmed_tasks(db, now)


_last_slot_regen_date: dict[str, str] = {}


async def _process_pre_arrival_reminders(db: TenantDatabase) -> None:
    """Queue 24h pre-arrival reminder emails once for confirmed paid bookings."""
    from app.booking_service import dispatch_booking_email

    now = datetime.now(UTC)
    horizon = now + timedelta(hours=24)
    cursor = db["bookings"].find(
        {
            "status": "confirmed",
            "payment_status": "paid",
            "pre_arrival_sent_at": {"$exists": False},
            "check_in": {"$gt": now, "$lte": horizon},
        }
    )
    async for doc in cursor:
        res = await db["bookings"].update_one(
            {"_id": doc["_id"], "pre_arrival_sent_at": {"$exists": False}},
            {"$set": {"pre_arrival_sent_at": now}},
        )
        if res.modified_count:
            await dispatch_booking_email(
                db,
                db.hotel_id,
                doc,
                email_type="pre_arrival_reminder",
            )


async def recovery_worker_loop() -> None:
    """Background asyncio loop iterating over all active hotels every 10 seconds."""
    from app.checkout_feedback_service import process_checkout_and_feedback_tick
    from app.hotel_setup_service import regenerate_all_restaurant_slots
    from app.platform import resolve_hotel_modules
    from app.table_booking_service import expire_stale_table_requests

    while True:
        try:
            if await db_manager.ping():
                raw_db = db_manager.get_database()
                today_key = datetime.now(UTC).date().isoformat()
                hotels = await list_active_hotels(raw_db)
                for hotel in hotels:
                    hid = str(hotel["_id"])
                    modules = resolve_hotel_modules(hotel)
                    token = current_hotel_id.set(hid)
                    try:
                        hdb = tenant_db(raw_db, hid)
                        if modules["booking"]:
                            await expire_stale_holds(hdb)
                            await _process_pre_arrival_reminders(hdb)
                        if modules["tables"]:
                            await expire_stale_table_requests(hdb)
                        await process_checkout_and_feedback_tick(hdb, hotel)
                        await run_recovery_tick(hdb)
                        if modules["tables"] and _last_slot_regen_date.get(hid) != today_key:
                            await regenerate_all_restaurant_slots(hdb, days=14)
                            _last_slot_regen_date[hid] = today_key
                    except (AutoReconnect, ServerSelectionTimeoutError) as exc:
                        logger.warning(
                            (
                                "Recovery worker skipped tick for hotel %s (transient "
                                "MongoDB reconnect: %s)"
                            ),
                            hid,
                            exc,
                        )
                    except Exception:
                        logger.exception("Recovery worker tick failed for hotel %s", hid)
                    finally:
                        current_hotel_id.reset(token)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Recovery worker loop failed")
        await asyncio.sleep(RECOVERY_INTERVAL_SECONDS)
