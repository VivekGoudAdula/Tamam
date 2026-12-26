"""Role-protected endpoints for guest, staff availability, and manager overview."""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.dependencies import get_user_tenant_db, require_role
from app.notifications import list_staff_notifications, mark_notification_read
from app.schemas import StaffAvailabilityActionRequest, UserOut
from app.staff_service import (
    DEFAULT_CAPACITY,
    compute_staff_availability,
    current_shift_name,
    get_active_task_counts,
    get_department_capacities,
    is_staff_scheduled_now,
)
from app.task_service import get_staff_for_user, record_audit_event

router = APIRouter(tags=["roles"])

ACTION_TO_TOGGLE = {
    "start_shift": "started",
    "break": "on_break",
    "end_shift": "ended",
}


async def _build_staff_availability(db: Any, staff_doc: dict[str, Any]) -> dict[str, Any]:
    """Compute current availability payload for one staff document."""
    now = datetime.now(UTC)
    today_iso = now.date().isoformat()
    shift_name = current_shift_name(now)
    dept = staff_doc["department"]

    shift_cursor = db["shifts"].find(
        {"date": today_iso, "shift": shift_name, "department": dept}
    )
    one_off_emails = {doc["staff_email"] async for doc in shift_cursor}
    scheduled = is_staff_scheduled_now(staff_doc, one_off_emails, now)

    capacities = await get_department_capacities(db)
    capacity = capacities.get(dept, DEFAULT_CAPACITY)
    counts = await get_active_task_counts(db)
    active_tasks = counts.get(str(staff_doc["_id"]), 0)

    availability = compute_staff_availability(
        staff_doc,
        active_tasks=active_tasks,
        capacity=capacity,
        on_shift_scheduled=scheduled,
    )
    return {
        "availability": availability,
        "shift_toggle": staff_doc.get("shift_toggle"),
        "active_tasks": active_tasks,
        "capacity": capacity,
        "on_shift_scheduled": scheduled,
    }


@router.get("/guest/home")
async def guest_home(
    current_user: Annotated[UserOut, Depends(require_role("guest"))],
) -> dict[str, Any]:
    """Return a placeholder payload for guests only."""
    return {
        "message": "Welcome to Tamam Guest Portal",
        "role": current_user.role,
        "name": current_user.name,
    }


@router.get("/staff/tasks")
async def staff_tasks(
    current_user: Annotated[UserOut, Depends(require_role("staff", "manager"))],
) -> dict[str, Any]:
    """Return a placeholder payload for staff and managers."""
    return {
        "message": "Tamam Staff Tasks",
        "role": current_user.role,
        "department": current_user.department,
        "tasks": [],
    }


@router.get("/staff/availability")
async def get_staff_availability(
    current_user: Annotated[UserOut, Depends(require_role("staff"))],
) -> dict[str, Any]:
    """Return the logged-in staff member's live availability, shift toggle, and capacity."""
    db = get_user_tenant_db(current_user)
    staff_doc = await get_staff_for_user(db, current_user)
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found")
    return await _build_staff_availability(db, staff_doc)


@router.post("/staff/availability")
async def update_staff_availability(
    payload: StaffAvailabilityActionRequest,
    current_user: Annotated[UserOut, Depends(require_role("staff"))],
) -> dict[str, Any]:
    """Toggle Start shift / Break / End shift for the logged-in staff member."""
    db = get_user_tenant_db(current_user)
    staff_doc = await get_staff_for_user(db, current_user)
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found")

    next_toggle = ACTION_TO_TOGGLE[payload.action]
    prev_toggle = staff_doc.get("shift_toggle")
    await db["staff"].update_one(
        {"_id": staff_doc["_id"]},
        {"$set": {"shift_toggle": next_toggle}},
    )
    staff_doc["shift_toggle"] = next_toggle

    result = await _build_staff_availability(db, staff_doc)
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="staff.availability_changed",
        task_id=str(staff_doc["_id"]),
        status_before=str(prev_toggle or "scheduled"),
        status_after=result["availability"],
        note=f"{current_user.name} toggled {payload.action} -> {result['availability']}",
    )
    return result


@router.get("/staff/notifications")
async def get_staff_notifications(
    current_user: Annotated[UserOut, Depends(require_role("staff"))],
) -> list[dict[str, Any]]:
    """Return recent notifications (new tasks, reminders, escalations) for the logged-in staff."""
    db = get_user_tenant_db(current_user)
    staff_doc = await get_staff_for_user(db, current_user)
    if staff_doc is None:
        return []
    return await list_staff_notifications(db, str(staff_doc["_id"]))


@router.post("/staff/notifications/{notification_id}/read")
async def read_staff_notification(
    notification_id: str,
    current_user: Annotated[UserOut, Depends(require_role("staff"))],
) -> dict[str, bool]:
    """Mark a staff notification as read."""
    db = get_user_tenant_db(current_user)
    staff_doc = await get_staff_for_user(db, current_user)
    if not staff_doc or not await mark_notification_read(
        db, str(staff_doc["_id"]), notification_id
    ):
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"ok": True}


@router.post("/staff/push-subscribe")
async def subscribe_staff_push(
    request: Request,
    current_user: Annotated[UserOut, Depends(require_role("staff"))],
) -> dict[str, bool]:
    """Store a Web Push subscription for the logged-in staff device."""
    db = get_user_tenant_db(current_user)
    staff_doc = await get_staff_for_user(db, current_user)
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found")
    sub = await request.json()
    endpoint = str(sub.get("endpoint") or "").strip()
    if not endpoint:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing endpoint")
    await db["push_subscriptions"].update_one(
        {"staff_id": str(staff_doc["_id"]), "endpoint": endpoint},
        {
            "$set": {
                "staff_id": str(staff_doc["_id"]),
                "user_id": current_user.id,
                "subscription": sub,
                "updated_at": datetime.now(UTC),
            }
        },
        upsert=True,
    )
    return {"ok": True}


@router.get("/manager/overview")
async def manager_overview(
    current_user: Annotated[UserOut, Depends(require_role("manager"))],
) -> dict[str, Any]:
    """Return a placeholder payload for managers only."""
    return {
        "message": "Tamam Manager Overview",
        "role": current_user.role,
        "name": current_user.name,
        "summary": {"open_requests": 0, "staff_on_duty": 2},
    }
