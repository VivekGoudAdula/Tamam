"""Authentication endpoints for staff/manager login and guest stay access."""

import time
from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.config import get_settings
from app.db import db_manager
from app.dependencies import ACTIVE_STAY_STATUSES, compute_stay_expiry, get_current_user
from app.schemas import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    DemoLoginRequest,
    LoginRequest,
    LoginResponse,
    StayLoginRequest,
    UserOut,
)
from app.security import (
    create_access_token,
    create_stay_access_token,
    hash_password,
    verify_password,
    verify_stay_qr_token,
)
from app.task_service import record_audit_event

router = APIRouter(prefix="/auth", tags=["auth"])

DEMO_EMAILS = {
    "staff": "housekeeping@tamam.hotel",
    "manager": "manager@tamam.hotel",
}

STAY_RATE_MAX = 10
STAY_RATE_WINDOW_SEC = 60.0
_ip_attempts: dict[str, list[float]] = defaultdict(list)
_code_attempts: dict[str, list[float]] = defaultdict(list)

GENERIC_STAY_ERROR = "Unable to verify stay access. Please check your details or contact reception."


def _check_rate_limit(bucket: dict[str, list[float]], key: str) -> bool:
    """Sliding-window rate limiter returning True if limit exceeded."""
    now = time.monotonic()
    recent = [t for t in bucket[key] if now - t < STAY_RATE_WINDOW_SEC]
    if len(recent) >= STAY_RATE_MAX:
        bucket[key] = recent
        return True
    recent.append(now)
    bucket[key] = recent
    return False


def _mask_booking_code(code: str | None) -> str:
    """Mask a booking code for audit logs (e.g. TM-1001 -> TM-10**)."""
    if not code:
        return "****"
    cleaned = code.strip()
    if len(cleaned) <= 3:
        return "***"
    return f"{cleaned[:3]}{'*' * (len(cleaned) - 3)}"


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest) -> LoginResponse:
    """Authenticate a staff or manager user by email and password and issue an 8-hour JWT."""
    normalized_email = payload.email.strip().lower()
    db = db_manager.get_database()
    user_doc = await db["users"].find_one({"email": normalized_email})

    if (
        user_doc is None
        or user_doc.get("role") == "guest"
        or not verify_password(payload.password, user_doc["password_hash"])
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if user_doc.get("active") is False:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Please contact your manager.",
        )

    token = create_access_token(user_id=str(user_doc["_id"]), role=user_doc["role"])
    return LoginResponse(
        access_token=token,
        name=user_doc["name"],
        role=user_doc["role"],
        must_change_password=bool(user_doc.get("must_change_password", False)),
    )


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    current_user: Annotated[UserOut, Depends(get_current_user)],
) -> dict[str, bool]:
    """Allow an authenticated staff or manager user to set a new password."""
    if current_user.role == "guest":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Stay sessions do not use passwords",
        )
    db = db_manager.get_database()
    user_doc = await db["users"].find_one({"_id": ObjectId(current_user.id)})
    if user_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if not user_doc.get("must_change_password"):
        if not payload.current_password or not verify_password(
            payload.current_password, user_doc["password_hash"]
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect",
            )

    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "password_hash": hash_password(payload.new_password),
                "must_change_password": False,
                "invite_token": None,
                "invite_expires_at": None,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="staff.password_changed",
        task_id=current_user.id,
        status_before=None,
        status_after="active",
        note=f"Password updated by {current_user.name}",
    )
    return {"ok": True}


@router.post("/accept-invite", response_model=LoginResponse)
async def accept_invite(payload: AcceptInviteRequest) -> LoginResponse:
    """Activate an invited staff account by setting its password from a one-time invite token."""
    db = db_manager.get_database()
    now = datetime.now(UTC)
    user_doc = await db["users"].find_one({"invite_token": payload.token.strip()})
    if user_doc is None or user_doc.get("active") is False:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired invite link",
        )
    expires_at = user_doc.get("invite_expires_at")
    if isinstance(expires_at, datetime):
        exp_utc = expires_at.replace(tzinfo=UTC) if expires_at.tzinfo is None else expires_at
        if now > exp_utc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired invite link",
            )

    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "password_hash": hash_password(payload.password),
                "must_change_password": False,
                "invite_token": None,
                "invite_expires_at": None,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=str(user_doc["_id"]),
        actor_role=user_doc["role"],
        actor_type="user",
        action="staff.invite_accepted",
        task_id=str(user_doc["_id"]),
        status_before="invited",
        status_after="active",
        note=f"Invite accepted by {user_doc['name']}",
    )
    token = create_access_token(user_id=str(user_doc["_id"]), role=user_doc["role"])
    return LoginResponse(
        access_token=token,
        name=user_doc["name"],
        role=user_doc["role"],
        must_change_password=False,
    )


@router.post("/stay-login", response_model=LoginResponse)
async def stay_login(payload: StayLoginRequest, request: Request) -> LoginResponse:
    """Authenticate a guest stay via booking code + last name or signed QR token."""
    client_ip = request.client.host if request.client else "unknown"
    code_key = (payload.booking_code or payload.token or "unknown").strip().upper()[:24]

    if _check_rate_limit(_ip_attempts, client_ip) or _check_rate_limit(_code_attempts, code_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please wait a moment and try again.",
        )

    db = db_manager.get_database()
    res_doc = None
    method = "code"

    if payload.token and payload.token.strip():
        method = "qr"
        parsed = verify_stay_qr_token(payload.token)
        if parsed is not None:
            res_id, stay_nonce = parsed
            try:
                res_oid = ObjectId(res_id)
                candidate = await db["reservations"].find_one({"_id": res_oid})
                if candidate and candidate.get("stay_nonce") == stay_nonce:
                    res_doc = candidate
            except InvalidId:
                res_doc = None
    elif payload.booking_code and payload.last_name:
        normalized_code = payload.booking_code.strip().upper()
        normalized_last = payload.last_name.strip().lower()
        candidate = await db["reservations"].find_one({"booking_code": normalized_code})
        if candidate and normalized_last:
            parts = candidate.get("guest_name", "").strip().split()
            actual_last = parts[-1].lower() if parts else ""
            if actual_last and actual_last == normalized_last:
                res_doc = candidate

    if res_doc is None or res_doc.get("status") not in ACTIVE_STAY_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_STAY_ERROR,
        )

    stay_expires_at = compute_stay_expiry(res_doc["check_out"])
    if datetime.now(UTC) > stay_expires_at:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_STAY_ERROR,
        )

    reservation_id = str(res_doc["_id"])
    stay_nonce = str(res_doc.get("stay_nonce") or reservation_id)
    token = create_stay_access_token(reservation_id, stay_nonce, stay_expires_at)

    await record_audit_event(
        db,
        actor_id=reservation_id,
        actor_role="guest",
        actor_type="user",
        action="stay.login",
        task_id=reservation_id,
        status_before=res_doc.get("status"),
        status_after=res_doc.get("status", "in_house"),
        note=(
            f"Stay login via {method} · Room {res_doc.get('room_number', '—')} · "
            f"Code {_mask_booking_code(res_doc.get('booking_code'))}"
        ),
    )

    return LoginResponse(
        access_token=token,
        name=res_doc["guest_name"],
        role="guest",
    )


@router.get("/me", response_model=UserOut)
async def read_current_user(
    current_user: Annotated[UserOut, Depends(get_current_user)],
) -> UserOut:
    """Return the authenticated user's or stay's profile without sensitive fields."""
    return current_user


@router.post("/demo-login", response_model=LoginResponse)
async def demo_login(payload: DemoLoginRequest) -> LoginResponse:
    """Issue a session token for a seeded demo role when DEMO_LOGIN_ENABLED=true."""
    if not get_settings().demo_login_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo login is disabled",
        )

    db = db_manager.get_database()

    if payload.role == "guest":
        res_doc = await db["reservations"].find_one(
            {"guest_email": "guest@tamam.hotel", "status": {"$in": list(ACTIVE_STAY_STATUSES)}}
        )
        if res_doc is None:
            res_doc = await db["reservations"].find_one({"status": "in_house"})
        if res_doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Seeded demo reservation not found",
            )
        reservation_id = str(res_doc["_id"])
        stay_nonce = str(res_doc.get("stay_nonce") or reservation_id)
        stay_expires_at = compute_stay_expiry(res_doc["check_out"])
        token = create_stay_access_token(reservation_id, stay_nonce, stay_expires_at)
        await record_audit_event(
            db,
            actor_id=reservation_id,
            actor_role="guest",
            actor_type="user",
            action="stay.login",
            task_id=reservation_id,
            status_before=res_doc.get("status"),
            status_after=res_doc.get("status", "in_house"),
            note=f"Demo stay login · Room {res_doc.get('room_number', '—')} · Code {_mask_booking_code(res_doc.get('booking_code'))}",
        )
        return LoginResponse(
            access_token=token,
            name=res_doc["guest_name"],
            role="guest",
        )

    email = DEMO_EMAILS[payload.role]
    user_doc = await db["users"].find_one({"email": email})
    if user_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Seeded demo account not found",
        )

    token = create_access_token(user_id=str(user_doc["_id"]), role=user_doc["role"])
    return LoginResponse(
        access_token=token,
        name=user_doc["name"],
        role=user_doc["role"],
    )
