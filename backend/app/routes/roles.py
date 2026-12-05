"""Role-protected placeholder endpoints for guest, staff, and manager."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.dependencies import require_role
from app.schemas import UserOut

router = APIRouter(tags=["roles"])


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
