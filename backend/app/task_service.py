"""Shared helpers for task serialization, SLA calculation, and append-only audit logging."""

from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.schemas import ActorType, Department, TaskPriority, TaskSource, UserOut

PRIORITY_ACK_MINUTES: dict[TaskPriority, int] = {
    "urgent": 5,
    "high": 10,
    "normal": 20,
    "low": 60,
}

PRIORITY_COMPLETE_MINUTES: dict[TaskPriority, int] = {
    "urgent": 15,
    "high": 30,
    "normal": 60,
    "low": 180,
}


def compute_ack_due_at(
    base_time: datetime,
    priority: TaskPriority,
    sla_scale: float = 1.0,
) -> datetime:
    """Compute acknowledgement SLA deadline scaled by sla_scale."""
    return base_time + timedelta(minutes=PRIORITY_ACK_MINUTES[priority] * sla_scale)


def compute_complete_due_at(
    base_time: datetime,
    priority: TaskPriority,
    sla_scale: float = 1.0,
) -> datetime:
    """Compute completion SLA deadline scaled by sla_scale."""
    return base_time + timedelta(minutes=PRIORITY_COMPLETE_MINUTES[priority] * sla_scale)


def parse_object_id(raw_id: str, label: str = "Resource") -> ObjectId:
    """Parse a MongoDB ObjectId string or raise 404."""
    try:
        return ObjectId(raw_id)
    except InvalidId as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{label} not found",
        ) from exc


def serialize_task(doc: dict[str, Any]) -> dict[str, Any]:
    """Convert a MongoDB task document into a JSON-serializable dict."""
    return {
        "id": str(doc["_id"]),
        "title": doc["title"],
        "description": doc.get("description", ""),
        "department": doc["department"],
        "priority": doc["priority"],
        "room": doc.get("room"),
        "guest_id": doc.get("guest_id"),
        "status": doc["status"],
        "assigned_to": doc.get("assigned_to"),
        "assigned_to_name": doc.get("assigned_to_name"),
        "created_by": doc["created_by"],
        "source": doc["source"],
        "created_at": doc["created_at"].isoformat(),
        "ack_due_at": doc["ack_due_at"].isoformat(),
        "completed_at": doc["completed_at"].isoformat() if doc.get("completed_at") else None,
        "note": doc.get("note"),
        "note_en": doc.get("note_en"),
        "details": doc.get("details"),
        "feasibility": doc.get("feasibility"),
        "instruction": doc.get("instruction"),
        "reminders": doc.get("reminders", 0),
        "reassign_count": doc.get("reassign_count", 0),
        "escalated": doc.get("escalated", False),
        "sla_flagged": doc.get("sla_flagged", False),
        "assignee_history": doc.get("assignee_history", []),
        "verification": doc.get("verification", "none"),
        "reopen_count": doc.get("reopen_count", 0),
        "reopened_by_guest": doc.get("reopened_by_guest", False),
    }


def serialize_audit(doc: dict[str, Any]) -> dict[str, Any]:
    """Convert a MongoDB audit_events document into a JSON-serializable dict."""
    return {
        "id": str(doc["_id"]),
        "timestamp": doc["timestamp"].isoformat(),
        "actor": doc["actor"],
        "action": doc["action"],
        "task_id": doc["task_id"],
        "status_before": doc.get("status_before"),
        "status_after": doc["status_after"],
        "note": doc.get("note"),
    }


async def get_staff_for_user(db: AsyncDatabase, user: UserOut) -> dict[str, Any] | None:
    """Find the staff record linked to a logged-in user by user_id or email."""
    staff_doc = await db["staff"].find_one({"user_id": user.id})
    if staff_doc is None:
        staff_doc = await db["staff"].find_one({"email": user.email})
    return staff_doc


async def get_sla_scale(db: Any) -> float:
    """Read sla_scale from the tenant settings collection, defaulting to 1.0."""
    doc = await db["settings"].find_one({"key": "app_settings"})
    if doc is None:
        doc = await db["settings"].find_one({"_id": "app_settings"})
    if doc and isinstance(doc.get("sla_scale"), (int, float)):
        return float(doc["sla_scale"])
    return 1.0


async def get_department_ack_due_at(
    db: Any, now: datetime, department: str, priority: TaskPriority, sla_scale: float
) -> datetime:
    """Compute ack_due_at using per-department/priority SLA settings if configured."""
    doc = await db["settings"].find_one({"key": "departments_sla"})
    depts = doc.get("departments") if doc and isinstance(doc.get("departments"), dict) else None
    if depts and isinstance(depts.get(department), dict):
        sla_map = depts[department].get("sla")
        if isinstance(sla_map, dict) and isinstance(sla_map.get(priority), dict):
            ack_min = sla_map[priority].get("acknowledge_minutes")
            if isinstance(ack_min, (int, float)) and ack_min > 0:
                return now + timedelta(minutes=float(ack_min) * sla_scale)
    return compute_ack_due_at(now, priority, sla_scale)


async def create_task_record(
    db: AsyncDatabase,
    *,
    title: str,
    description: str,
    department: Department,
    priority: TaskPriority,
    room: str | None,
    guest_id: str | None,
    created_by: str,
    source: TaskSource,
    actor_id: str,
    actor_role: str,
    actor_type: ActorType,
    audit_note: str | None = None,
    details: dict[str, Any] | None = None,
    feasibility: dict[str, Any] | str | None = None,
) -> dict[str, Any]:
    """Insert a new task document and append its task.created audit event."""
    now = datetime.now(UTC)
    sla_scale = await get_sla_scale(db)
    doc: dict[str, Any] = {
        "title": title.strip(),
        "description": description.strip(),
        "department": department,
        "priority": priority,
        "room": room.strip() if room else None,
        "guest_id": guest_id,
        "status": "open",
        "assigned_to": None,
        "assigned_to_name": None,
        "assigned_at": None,
        "acknowledged_at": None,
        "created_by": created_by,
        "source": source,
        "created_at": now,
        "ack_due_at": await get_department_ack_due_at(db, now, department, priority, sla_scale),
        "complete_due_at": None,
        "completed_at": None,
        "note": None,
        "reminders": 0,
        "reassign_count": 0,
        "escalated": False,
        "ack_reminded": False,
        "complete_reminded": False,
        "assignee_history": [],
        "verification": "none",
        "verification_due_at": None,
        "reopen_count": 0,
        "reopened_by_guest": False,
        "last_completed_by": None,
    }
    if details is not None:
        doc["details"] = details
    if feasibility is not None:
        doc["feasibility"] = feasibility

    result = await db["tasks"].insert_one(doc)
    doc["_id"] = result.inserted_id

    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role=actor_role,
        actor_type=actor_type,
        action="task.created",
        task_id=str(result.inserted_id),
        status_before=None,
        status_after="open",
        note=audit_note,
    )
    return serialize_task(doc)


async def get_guest_reply_language_by_id(db: AsyncDatabase, guest_id: str | None) -> str:
    """Resolve a guest's reply_language (en|ar|hi|ru) from users or guests."""
    if not guest_id:
        return "en"
    try:
        stay = await db["reservations"].find_one({"_id": ObjectId(guest_id)}, {"reply_language": 1})
        if stay and stay.get("reply_language"):
            return str(stay["reply_language"])
        user_doc = await db["users"].find_one(
            {"_id": ObjectId(guest_id)}, {"reply_language": 1, "email": 1}
        )
    except Exception:
        return "en"
    if user_doc:
        lang = user_doc.get("reply_language")
        if lang in {"en", "ar", "hi", "ru"}:
            return str(lang)
        guest_doc = await db["guests"].find_one({"email": user_doc.get("email")})
        if guest_doc:
            g_lang = guest_doc.get("reply_language") or guest_doc.get("preferred_language")
            if g_lang in {"en", "ar", "hi", "ru"}:
                return str(g_lang)
    return "en"


def format_confirmation_prompt(title: str, reply_language: str) -> str:
    """Fixed template asking the guest to confirm a completed task."""
    templates = {
        "en": f"{title} is marked done. Did it go well?",
        "ar": f"تم تحديد ({title}) كمكتمل. هل تم الأمر بشكل جيد؟",
        "hi": f"{title} को पूर्ण चिह्नित किया गया है। क्या सब ठीक रहा?",
        "ru": f"{title} отмечено как выполненное. Всё прошло хорошо?",
    }
    return templates.get(reply_language, templates["en"])


def format_reopened_reply(reply_language: str) -> str:
    """Fixed template informing the guest that their reopened request is being handled."""
    templates = {
        ("en"): (
            "We are sorry this was not resolved. We have reopened your request with higher "
            "priority and our team is on it now."
        ),
        "ar": "نأسف لعدم حل المشكلة. لقد أعدنا فتح طلبك بأولوية أعلى وفريقنا يتعامل معه الآن.",
        ("hi"): (
            "हमें खेद है कि यह हल नहीं हुआ। हमने आपके अनुरोध को उच्च प्राथमिकता के साथ फिर "
            "से खोल दिया है और हमारी टीम इस पर काम कर रही है।"
        ),
        ("ru"): (
            "Нам жаль, что проблема не была решена. Мы повторно открыли ваш запрос с "
            "повышенным приоритетом, и наша команда уже занимается им."
        ),
    }
    return templates.get(reply_language, templates["en"])


async def trigger_guest_confirmation(
    db: AsyncDatabase,
    task_doc: dict[str, Any],
    now: datetime,
    sla_scale: float,
) -> None:
    """Set verification='pending' on a completed guest task and message the guest."""
    guest_id = task_doc.get("guest_id")
    if not guest_id:
        return

    due_at = now + timedelta(minutes=10 * sla_scale)
    await db["tasks"].update_one(
        {"_id": task_doc["_id"]},
        {
            "$set": {
                "verification": "pending",
                "verification_due_at": due_at,
                "last_completed_by": task_doc.get("assigned_to"),
            }
        },
    )

    reply_language = await get_guest_reply_language_by_id(db, guest_id)
    msg_text = format_confirmation_prompt(task_doc["title"], reply_language)
    await db["chat_messages"].insert_one(
        {
            "guest_id": guest_id,
            "role": "assistant",
            "content": msg_text,
            "tasks_created": [],
            "created_at": now,
        }
    )

    await record_audit_event(
        db,
        actor_id="system",
        actor_role="system",
        actor_type="system",
        action="task.confirmation_requested",
        task_id=str(task_doc["_id"]),
        status_before="completed",
        status_after="completed",
        note="Guest confirmation requested",
    )


def _bump_priority(priority: str) -> TaskPriority:
    """Raise priority by one level (max urgent)."""
    order: list[TaskPriority] = ["low", "normal", "high", "urgent"]
    if priority not in order:
        return "high"
    idx = order.index(priority)  # type: ignore[arg-type]
    return order[min(idx + 1, len(order) - 1)]


async def confirm_guest_task(
    db: AsyncDatabase,
    *,
    task_id: str,
    guest_id: str,
    actor_type: ActorType = "user",
) -> dict[str, Any]:
    """Mark a guest's pending-verification task as confirmed."""
    oid = parse_object_id(task_id, "Task")
    doc = await db["tasks"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if doc.get("guest_id") != guest_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if doc.get("verification") != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Task is not awaiting guest confirmation",
        )

    await db["tasks"].update_one(
        {"_id": oid},
        {"$set": {"verification": "confirmed", "verification_due_at": None}},
    )
    await record_audit_event(
        db,
        actor_id=guest_id,
        actor_role="guest",
        actor_type=actor_type,
        action="task.confirmed",
        task_id=task_id,
        status_before="completed",
        status_after="completed",
        note="Guest confirmed resolution",
    )
    updated = await db["tasks"].find_one({"_id": oid})
    return serialize_task(updated)


async def report_guest_issue(
    db: AsyncDatabase,
    *,
    task_id: str,
    guest_id: str,
    note: str | None = None,
    actor_type: ActorType = "user",
) -> dict[str, Any]:
    """Reopen a completed task on guest complaint, bump priority, and pick another staffer."""
    oid = parse_object_id(task_id, "Task")
    doc = await db["tasks"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if doc.get("guest_id") != guest_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if doc.get("verification") != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Task is not awaiting guest confirmation",
        )

    now = datetime.now(UTC)
    sla_scale = await get_sla_scale(db)
    next_priority = _bump_priority(doc["priority"])
    new_reopen_count = int(doc.get("reopen_count", 0)) + 1
    exclude_id = doc.get("last_completed_by") or doc.get("assigned_to")

    from app.staff_service import pick_ranked_staff_v2

    picked = await pick_ranked_staff_v2(
        db,
        doc["department"],
        now,
        priority=next_priority,
        exclude_ids={exclude_id} if exclude_id else set(),
        preferred_language=await get_guest_reply_language_by_id(db, guest_id),
    )
    next_staff = picked[0] if picked else None

    update_fields: dict[str, Any] = {
        "status": "assigned" if picked else "queued",
        "assigned_to": None,
        "assigned_to_name": None,
        "instruction": None,
        "priority": next_priority,
        "verification": "reopened",
        "verification_due_at": None,
        "reopen_count": new_reopen_count,
        "reopened_by_guest": True,
        "completed_at": None,
        "assigned_at": now,
        "ack_due_at": compute_ack_due_at(now, next_priority, sla_scale),
        "ack_reminded": False,
        "complete_due_at": None,
        "complete_reminded": False,
        "note": note.strip() if note and note.strip() else doc.get("note"),
    }

    update_ops: dict[str, Any] = {"$set": update_fields}
    if next_staff is not None:
        from app.translation import translate_task_instruction

        next_sid = str(next_staff["_id"])
        update_fields["assigned_to"] = next_sid
        update_fields["assigned_to_name"] = next_staff["name"]
        update_fields["instruction"] = await translate_task_instruction(db, doc, next_staff)
        update_ops["$push"] = {
            "assignee_history": {
                "staff_id": next_sid,
                "staff_name": next_staff["name"],
                "assigned_at": now.isoformat(),
            }
        }

    else:
        update_fields["assigned_at"] = None

    if new_reopen_count >= 2:
        update_fields["escalated"] = True

    await db["tasks"].update_one({"_id": oid}, update_ops)

    clean_note = note.strip() if note and note.strip() else None
    audit_note = "guest reported not resolved" + (f": {clean_note}" if clean_note else "")
    await record_audit_event(
        db,
        actor_id=guest_id,
        actor_role="guest",
        actor_type=actor_type,
        action="task.reopened",
        task_id=task_id,
        status_before="completed",
        status_after=update_fields["status"],
        note=audit_note
        + (
            f" · reassigned {next_staff['name']} {picked[1]}"
            if picked
            else " · queued, no replacement"
        ),
    )

    if new_reopen_count >= 2:
        await db["alerts"].insert_one(
            {
                "type": "escalation",
                "room": doc.get("room") or "—",
                "guest_id": guest_id,
                "guest_name": update_fields.get("assigned_to_name") or "Unassigned",
                "summary": f"{doc['title']} — Escalated after {new_reopen_count} guest reopens",
                "task_id": task_id,
                "acknowledged": False,
                "acknowledged_by": None,
                "acknowledged_at": None,
                "created_at": now,
            }
        )
        await record_audit_event(
            db,
            actor_id="system",
            actor_role="system",
            actor_type="system",
            action="task.escalated",
            task_id=task_id,
            status_before="assigned",
            status_after="assigned",
            note=f"Escalated after {new_reopen_count} guest reopens",
        )

    updated = await db["tasks"].find_one({"_id": oid})
    return serialize_task(updated)


async def record_audit_event(
    db: AsyncDatabase,
    *,
    actor_id: str,
    actor_role: str,
    actor_type: ActorType = "user",
    action: str,
    task_id: str,
    status_before: str | None = None,
    status_after: str = "updated",
    note: str | None = None,
) -> None:
    """Append an immutable audit event for a task state change."""
    await db["audit_events"].insert_one(
        {
            "timestamp": datetime.now(UTC),
            "actor": {
                "id": actor_id,
                "role": actor_role,
                "type": actor_type,
            },
            "action": action,
            "task_id": task_id,
            "status_before": status_before,
            "status_after": status_after,
            "note": note,
        }
    )


async def set_room_status_audited(
    db: Any,
    *,
    room_number: str,
    new_status: str,
    actor_id: str,
    actor_role: str,
    actor_type: ActorType = "user",
    reason: str | None = None,
    task_id: str | None = None,
) -> dict[str, Any] | None:
    """Update a room's live status and append an immutable audit event."""
    num = room_number.strip()
    existing = await db["rooms"].find_one({"number": num})
    if existing is None:
        return None
    prev_status = str(existing.get("status", "unknown"))
    updates: dict[str, Any] = {"status": new_status, "updated_at": datetime.now(UTC)}
    if new_status == "out_of_order":
        updates["out_of_order_reason"] = (reason or "").strip() or "Engineering maintenance"
    else:
        updates["out_of_order_reason"] = None
    updated = await db["rooms"].find_one_and_update(
        {"_id": existing["_id"]},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    note = f"Room {num} status: {prev_status} -> {new_status}"
    if reason:
        note += f" ({reason.strip()})"
    await record_audit_event(
        db,
        actor_id=actor_id,
        actor_role=actor_role,
        actor_type=actor_type,
        action="room.status_changed",
        task_id=task_id or str(existing["_id"]),
        status_before=prev_status,
        status_after=new_status,
        note=note,
    )
    return updated


async def apply_task_completion_side_effects(
    db: Any,
    task_doc: dict[str, Any],
    *,
    actor_id: str,
    actor_role: str,
    actor_type: ActorType = "user",
) -> None:
    """Decrement inventory atomically (flagging shortages/low-stock) and mark room clean
    on housekeeping completion.
    """
    now = datetime.now(UTC)
    task_id = str(task_doc["_id"])

    # 1. Atomic inventory consumption when task details specify {item, quantity}
    details = task_doc.get("details")
    if isinstance(details, dict) and details.get("item"):
        item_query = str(details.get("item") or "").strip().lower()
        try:
            qty = int(details.get("quantity") or 1)
        except (TypeError, ValueError):
            qty = 1
        if item_query and qty > 0:
            singular = item_query.rstrip("s") if len(item_query) > 3 else item_query
            items = await db["inventory"].find({}).to_list(length=500)
            matched = next(
                (
                    d
                    for d in items
                    if item_query in str(d.get("name", "")).lower()
                    or singular in str(d.get("name", "")).lower()
                    or item_query == str(d.get("sku", "")).lower()
                    or item_query in str(d.get("category", "")).lower()
                ),
                None,
            )
            if matched is None:
                msg = f"Inventory item '{details.get('item')}' not found for task {task_id}"
                await db["tasks"].update_one(
                    {"_id": task_doc["_id"]},
                    {"$set": {"inventory_shortage": True, "inventory_shortage_note": msg}},
                )
                await db["alerts"].insert_one(
                    {
                        "type": "inventory_shortage",
                        "room": task_doc.get("room") or "—",
                        "guest_name": str(details.get("item")),
                        "summary": msg,
                        "task_id": task_id,
                        "acknowledged": False,
                        "created_at": now,
                    }
                )
                await record_audit_event(
                    db,
                    actor_id=actor_id,
                    actor_role=actor_role,
                    actor_type=actor_type,
                    action="inventory.shortage",
                    task_id=task_id,
                    status_before=None,
                    status_after="shortage",
                    note=msg,
                )
            else:
                updated_inv = await db["inventory"].find_one_and_update(
                    {"_id": matched["_id"], "stock": {"$gte": qty}},
                    {"$inc": {"stock": -qty}, "$set": {"updated_at": now}},
                    return_document=ReturnDocument.AFTER,
                )
                if updated_inv is None:
                    avail = int(matched.get("stock", 0))
                    msg = (
                        "Insufficient stock for '"
                        f"{matched['name']}"
                        "': needed "
                        f"{qty}"
                        ", available "
                        f"{avail}"
                    )
                    await db["tasks"].update_one(
                        {"_id": task_doc["_id"]},
                        {"$set": {"inventory_shortage": True, "inventory_shortage_note": msg}},
                    )
                    await db["alerts"].insert_one(
                        {
                            "type": "inventory_shortage",
                            "room": task_doc.get("room") or "—",
                            "guest_name": matched["name"],
                            "summary": msg,
                            "task_id": task_id,
                            "acknowledged": False,
                            "created_at": now,
                        }
                    )
                    await record_audit_event(
                        db,
                        actor_id=actor_id,
                        actor_role=actor_role,
                        actor_type=actor_type,
                        action="inventory.shortage",
                        task_id=task_id,
                        status_before=str(avail),
                        status_after="shortage",
                        note=msg,
                    )
                else:
                    rem = int(updated_inv["stock"])
                    await record_audit_event(
                        db,
                        actor_id=actor_id,
                        actor_role=actor_role,
                        actor_type=actor_type,
                        action="inventory.consumed",
                        task_id=task_id,
                        status_before=str(rem + qty),
                        status_after=str(rem),
                        note=(
                            "Consumed "
                            f"{qty}"
                            " "
                            f"{updated_inv.get('unit', 'pcs')}"
                            " of '"
                            f"{matched['name']}"
                            "' (remaining "
                            f"{rem}"
                            ")"
                        ),
                    )
                    threshold = int(
                        updated_inv.get("low_threshold", updated_inv.get("min_threshold", 0))
                    )
                    if rem <= threshold and not updated_inv.get("low_stock_alerted"):
                        flagged = await db["inventory"].find_one_and_update(
                            {"_id": updated_inv["_id"], "low_stock_alerted": {"$ne": True}},
                            {"$set": {"low_stock_alerted": True}},
                        )
                        if flagged is not None:
                            await db["alerts"].insert_one(
                                {
                                    "type": "low_stock",
                                    "item_id": str(updated_inv["_id"]),
                                    "room": task_doc.get("room") or "—",
                                    "guest_name": updated_inv["name"],
                                    ("summary"): (
                                        "Low stock: "
                                        f"{updated_inv['name']}"
                                        " ("
                                        f"{rem}"
                                        " "
                                        f"{updated_inv.get('unit', 'pcs')}"
                                        " left, threshold "
                                        f"{threshold}"
                                        ")"
                                    ),
                                    "acknowledged": False,
                                    "created_at": now,
                                }
                            )

    # 2. Housekeeping completion sets room status to clean
    if task_doc.get("department") == "housekeeping" and task_doc.get("room"):
        await set_room_status_audited(
            db,
            room_number=str(task_doc["room"]),
            new_status="clean",
            actor_id=actor_id,
            actor_role=actor_role,
            actor_type=actor_type,
            reason="Housekeeping task completed",
            task_id=task_id,
        )
