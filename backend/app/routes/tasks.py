"""Task lifecycle endpoints with role permissions, transition checks, and audit logging."""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.dependencies import ensure_not_support_view, get_user_tenant_db, require_role
from app.notifications import notify_staff
from app.schemas import (
    Department,
    RoomLiveStatusRequest,
    TaskActionNote,
    TaskAssign,
    TaskCreate,
    TaskStatus,
    UserOut,
)
from app.task_service import (
    apply_task_completion_side_effects,
    compute_ack_due_at,
    compute_complete_due_at,
    create_task_record,
    get_sla_scale,
    get_staff_for_user,
    parse_object_id,
    record_audit_event,
    serialize_task,
    set_room_status_audited,
    trigger_guest_confirmation,
)
from app.translation import translate_staff_note_to_en, translate_task_instruction

router = APIRouter(prefix="/tasks", tags=["tasks"])

ManagerUser = Annotated[UserOut, Depends(require_role("manager"))]
StaffOrManagerUser = Annotated[UserOut, Depends(require_role("staff", "manager"))]


def _ensure_transition(current: str, allowed_from: set[str], target: str) -> None:
    """Raise 409 Conflict if the current status cannot transition to target."""
    if current not in allowed_from:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition task from '{current}' to '{target}'",
        )


def _format_behalf_note(staff_name: str | None, user_note: str | None) -> str:
    """Format an audit note when a manager acts on behalf of an assigned staff member."""
    target = staff_name or "unassigned staff"
    prefix = f"on behalf of {target}"
    if user_note and user_note.strip():
        return f"{prefix}: {user_note.strip()}"
    return prefix


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Create a manual task (manager only)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    return await create_task_record(
        db,
        title=payload.title,
        description=payload.description,
        department=payload.department,
        priority=payload.priority,
        room=payload.room,
        guest_id=payload.guest_id,
        created_by=current_user.id,
        source="manual",
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
    )


@router.get("")
async def list_tasks(
    current_user: StaffOrManagerUser,
    task_status: TaskStatus | None = Query(None, alias="status"),
    department: Department | None = Query(None),
) -> list[dict[str, Any]]:
    """List tasks (managers see all with optional filters; staff see only their own)."""
    db = get_user_tenant_db(current_user)
    query: dict[str, Any] = {}

    if current_user.role == "staff":
        staff_doc = await get_staff_for_user(db, current_user)
        if staff_doc is None:
            return []
        query["assigned_to"] = str(staff_doc["_id"])
    else:
        if task_status is not None:
            query["status"] = task_status
        if department is not None:
            query["department"] = department

    cursor = db["tasks"].find(query).sort("created_at", -1)
    return [serialize_task(doc) async for doc in cursor]


@router.get("/{task_id}")
async def get_task(task_id: str, current_user: StaffOrManagerUser) -> dict[str, Any]:
    """Fetch a single task by ID (staff may only view tasks assigned to them)."""
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(task_id, "Task")
    doc = await db["tasks"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    if current_user.role == "staff":
        staff_doc = await get_staff_for_user(db, current_user)
        if staff_doc is None or doc.get("assigned_to") != str(staff_doc["_id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to view this task",
            )

    return serialize_task(doc)


@router.post("/{task_id}/assign")
async def assign_task(
    task_id: str,
    payload: TaskAssign,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Assign a task to a staff member (manager only)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    task_oid = parse_object_id(task_id, "Task")
    staff_oid = parse_object_id(payload.staff_id, "Staff")

    task_doc = await db["tasks"].find_one({"_id": task_oid})
    if task_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    _ensure_transition(task_doc["status"], {"open", "queued", "assigned"}, "assigned")

    staff_doc = await db["staff"].find_one({"_id": staff_oid})
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")

    status_before = task_doc["status"]
    now = datetime.now(UTC)
    sla_scale = await get_sla_scale(db)
    staff_id_str = str(staff_doc["_id"])
    instruction = await translate_task_instruction(db, task_doc, staff_doc)
    await db["tasks"].update_one(
        {"_id": task_oid},
        {
            "$set": {
                "status": "assigned",
                "assigned_to": staff_id_str,
                "assigned_to_name": staff_doc["name"],
                "assigned_at": now,
                "ack_due_at": compute_ack_due_at(now, task_doc["priority"], sla_scale),
                "ack_reminded": False,
                "instruction": instruction,
            },
            "$push": {
                "assignee_history": {
                    "staff_id": staff_id_str,
                    "staff_name": staff_doc["name"],
                    "assigned_at": now.isoformat(),
                }
            },
        },
    )
    updated = await db["tasks"].find_one({"_id": task_oid})

    audit_note = payload.note.strip() if payload.note else f"Assigned to {staff_doc['name']}"
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="task.assigned",
        task_id=task_id,
        status_before=status_before,
        status_after="assigned",
        note=audit_note,
    )
    await notify_staff(
        db,
        staff_id_str,
        kind="new_task",
        title=f"New {task_doc['priority']} task · Room {task_doc.get('room') or '—'}",
        body=task_doc.get("title", "New task assigned"),
        task_id=task_id,
    )
    return serialize_task(updated)


@router.post("/{task_id}/acknowledge")
async def acknowledge_task(
    task_id: str,
    current_user: StaffOrManagerUser,
    payload: TaskActionNote | None = None,
) -> dict[str, Any]:
    """Acknowledge an assigned task (assigned staff or manager on behalf)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    task_oid = parse_object_id(task_id, "Task")
    task_doc = await db["tasks"].find_one({"_id": task_oid})
    if task_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    if current_user.role == "staff":
        staff_doc = await get_staff_for_user(db, current_user)
        if staff_doc is None or task_doc.get("assigned_to") != str(staff_doc["_id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only acknowledge tasks assigned to you",
            )

    _ensure_transition(task_doc["status"], {"assigned"}, "acknowledged")

    user_note = payload.note.strip() if payload and payload.note else None
    now = datetime.now(UTC)
    sla_scale = await get_sla_scale(db)
    await db["tasks"].update_one(
        {"_id": task_oid},
        {
            "$set": {
                "status": "acknowledged",
                "acknowledged_at": now,
                "complete_due_at": compute_complete_due_at(now, task_doc["priority"], sla_scale),
                "complete_reminded": False,
            }
        },
    )
    updated = await db["tasks"].find_one({"_id": task_oid})

    audit_note = (
        _format_behalf_note(task_doc.get("assigned_to_name"), user_note)
        if current_user.role == "manager"
        else user_note
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="task.acknowledged",
        task_id=task_id,
        status_before="assigned",
        status_after="acknowledged",
        note=audit_note,
    )
    await notify_staff(
        db,
        staff_id_str,
        kind="new_task",
        title=f"New {task_doc['priority']} task · Room {task_doc.get('room') or '—'}",
        body=task_doc.get("title", "New task assigned"),
        task_id=task_id,
    )
    return serialize_task(updated)


@router.post("/{task_id}/complete")
async def complete_task(
    task_id: str,
    current_user: StaffOrManagerUser,
    payload: TaskActionNote | None = None,
) -> dict[str, Any]:
    """Complete an acknowledged task (assigned staff or manager on behalf)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    task_oid = parse_object_id(task_id, "Task")
    task_doc = await db["tasks"].find_one({"_id": task_oid})
    if task_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    if current_user.role == "staff":
        staff_doc = await get_staff_for_user(db, current_user)
        if staff_doc is None or task_doc.get("assigned_to") != str(staff_doc["_id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only complete tasks assigned to you",
            )

    _ensure_transition(task_doc["status"], {"acknowledged"}, "completed")

    user_note = payload.note.strip() if payload and payload.note else None
    source_lang = "en"
    if current_user.role == "staff":
        staff_doc = await get_staff_for_user(db, current_user)
        if staff_doc and staff_doc.get("languages"):
            source_lang = str(staff_doc["languages"][0])
    note_en = await translate_staff_note_to_en(
        db,
        task_id=task_id,
        note=user_note,
        source_lang=source_lang,
    )
    completed_at = datetime.now(UTC)
    await db["tasks"].update_one(
        {"_id": task_oid},
        {
            "$set": {
                "status": "completed",
                "completed_at": completed_at,
                "note": user_note,
                "note_en": note_en,
            }
        },
    )
    updated = await db["tasks"].find_one({"_id": task_oid})

    audit_note = (
        _format_behalf_note(task_doc.get("assigned_to_name"), user_note)
        if current_user.role == "manager"
        else user_note
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="task.completed",
        task_id=task_id,
        status_before="acknowledged",
        status_after="completed",
        note=audit_note,
    )
    await apply_task_completion_side_effects(
        db,
        updated,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
    )
    updated = await db["tasks"].find_one({"_id": task_oid})
    await notify_staff(
        db,
        staff_id_str,
        kind="new_task",
        title=f"New {task_doc['priority']} task · Room {task_doc.get('room') or '—'}",
        body=task_doc.get("title", "New task assigned"),
        task_id=task_id,
    )
    sla_scale = await get_sla_scale(db)
    await trigger_guest_confirmation(db, updated, completed_at, sla_scale)
    updated = await db["tasks"].find_one({"_id": task_oid})
    return serialize_task(updated)


@router.post("/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    current_user: ManagerUser,
    payload: TaskActionNote | None = None,
) -> dict[str, Any]:
    """Cancel an active task (manager only)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    task_oid = parse_object_id(task_id, "Task")
    task_doc = await db["tasks"].find_one({"_id": task_oid})
    if task_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    _ensure_transition(task_doc["status"], {"open", "assigned", "acknowledged"}, "cancelled")

    status_before = task_doc["status"]
    user_note = payload.note.strip() if payload and payload.note else None
    await db["tasks"].update_one(
        {"_id": task_oid},
        {"$set": {"status": "cancelled", "note": user_note}},
    )
    updated = await db["tasks"].find_one({"_id": task_oid})

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="task.cancelled",
        task_id=task_id,
        status_before=status_before,
        status_after="cancelled",
        note=user_note,
    )
    return serialize_task(updated)


@router.post("/{task_id}/reopen")
async def reopen_task(
    task_id: str,
    current_user: ManagerUser,
    payload: TaskActionNote | None = None,
) -> dict[str, Any]:
    """Reopen a completed task back to assigned status (manager only)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    task_oid = parse_object_id(task_id, "Task")
    task_doc = await db["tasks"].find_one({"_id": task_oid})
    if task_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    _ensure_transition(task_doc["status"], {"completed"}, "assigned")

    user_note = payload.note.strip() if payload and payload.note else None
    await db["tasks"].update_one(
        {"_id": task_oid},
        {"$set": {"status": "assigned", "completed_at": None}},
    )
    updated = await db["tasks"].find_one({"_id": task_oid})

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="task.reopened",
        task_id=task_id,
        status_before="completed",
        status_after="assigned",
        note=user_note,
    )
    return serialize_task(updated)


@router.patch("/rooms/{room_number}/status")
async def update_room_live_status(
    room_number: str,
    payload: RoomLiveStatusRequest,
    current_user: StaffOrManagerUser,
) -> dict[str, Any]:
    """Allow engineering (out_of_order/back) or manager (override) to update room status."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    if current_user.role == "staff":
        staff_doc = await get_staff_for_user(db, current_user)
        dept = staff_doc.get("department") if staff_doc else current_user.department
        if dept != "engineering":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only engineering staff or managers can change room operational status",
            )
        if payload.status not in {"out_of_order", "clean", "available"}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Engineering can only set room out_of_order or back to clean/available",
            )
        if payload.status == "out_of_order" and not (payload.reason and payload.reason.strip()):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A reason is required when marking a room out_of_order",
            )

    updated = await set_room_status_audited(
        db,
        room_number=room_number,
        new_status=payload.status,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        reason=payload.reason,
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")
    return {
        "id": str(updated["_id"]),
        "number": updated["number"],
        "status": updated["status"],
        "out_of_order_reason": updated.get("out_of_order_reason"),
    }
