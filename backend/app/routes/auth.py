"""Authentication endpoints for staff/manager/super_admin login and guest stay access."""

import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.db import db_manager
from app.dependencies import ACTIVE_STAY_STATUSES, get_current_user, reservation_expiry
from app.email_service import queue_invite_email
from app.platform import (
    find_reservation_for_login,
    find_user_by_email,
    find_user_by_id,
    find_user_by_invite_token,
    get_hotel_by_id,
    get_hotel_by_slug,
    record_platform_audit,
    update_user_by_id,
)
from app.safety import mask_email
from app.schemas import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    StayLoginRequest,
    UserOut,
)
from app.security import (
    create_access_token,
    create_stay_access_token,
    generate_invite_token,
    hash_password,
    verify_password,
    verify_stay_qr_token,
)
from app.task_service import record_audit_event
from app.tenant import tenant_db

router = APIRouter(prefix="/auth", tags=["auth"])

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
    """Authenticate a super_admin, manager, or staff user and issue a JWT."""
    db = db_manager.get_database()
    user_doc = await find_user_by_email(db, payload.email)

    if (
        user_doc is None
        or user_doc.get("role") == "guest"
        or not user_doc.get("password_hash")
        or not verify_password(payload.password, user_doc["password_hash"])
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if user_doc.get("status") == "deactivated" or user_doc.get("active") is False:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Account is inactive or awaiting invite activation. Please check your "
                "invite email or contact your manager."
            ),
        )

    role = user_doc["role"]
    hotel_id = user_doc.get("hotel_id")
    if role != "super_admin":
        if not isinstance(hotel_id, str) or not hotel_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is not assigned to an active hotel.",
            )
        hotel_doc = await get_hotel_by_id(db, hotel_id)
        if hotel_doc is None or hotel_doc.get("status") != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Hotel access is currently suspended.",
            )

    token = create_access_token(
        user_id=str(user_doc["_id"]),
        role=role,
        hotel_id=hotel_id if role != "super_admin" else None,
    )
    return LoginResponse(
        access_token=token,
        name=user_doc["name"],
        role=role,
        must_change_password=bool(user_doc.get("must_change_password", False)),
    )


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    current_user: Annotated[UserOut, Depends(get_current_user)],
) -> dict[str, bool]:
    """Allow an authenticated staff, manager, or super_admin user to set a new password."""
    if current_user.role == "guest":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Stay sessions do not use passwords",
        )
    db = db_manager.get_database()
    user_doc = await find_user_by_id(db, current_user.id)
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

    await update_user_by_id(
        db,
        user_doc["_id"],
        {
            "password_hash": hash_password(payload.new_password),
            "must_change_password": False,
            "invite_token": None,
            "invite_expires_at": None,
        },
    )
    if current_user.hotel_id:
        await record_audit_event(
            tenant_db(db, current_user.hotel_id),
            actor_id=current_user.id,
            actor_role=current_user.role,
            actor_type="user",
            action="staff.password_changed",
            task_id=current_user.id,
            status_before=None,
            status_after="active",
            note=f"Password updated by {current_user.name}",
        )
    else:
        await record_platform_audit(
            db,
            actor_id=current_user.id,
            actor_email=current_user.email,
            action="super_admin.password_changed",
            note="Super admin password updated",
        )
    return {"ok": True}


def _validate_password_strength(password: str) -> None:
    """Enforce minimum password strength: 8+ chars with at least one letter and one digit."""
    if (
        len(password) < 8
        or not any(c.isalpha() for c in password)
        or not any(c.isdigit() for c in password)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters and include a letter and a number",
        )


@router.get("/invite-info")
async def get_invite_info(token: str = Query(..., min_length=8)) -> dict[str, Any]:
    """Validate an invite or reset token before displaying the set-password form."""
    db = db_manager.get_database()
    now = datetime.now(UTC)
    user_doc = await find_user_by_invite_token(db, token)
    if user_doc is None or user_doc.get("status") == "deactivated":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This link has expired or has already been used. Ask your manager to resend.",
        )
    expires_at = user_doc.get("invite_expires_at")
    if isinstance(expires_at, datetime):
        exp_utc = expires_at.replace(tzinfo=UTC) if expires_at.tzinfo is None else expires_at
        if now > exp_utc:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail=(
                    "This link has expired or has already been used. Ask your manager to resend."
                ),
            )
    hotel_name = "Tamam"
    if user_doc.get("hotel_id"):
        hotel_doc = await get_hotel_by_id(db, str(user_doc["hotel_id"]))
        if hotel_doc:
            hotel_name = hotel_doc.get("name", hotel_name)
    return {
        "valid": True,
        "purpose": user_doc.get("invite_purpose", "invite"),
        "name": user_doc.get("name", ""),
        "role": user_doc.get("role", "staff"),
        "email_masked": mask_email(user_doc.get("email", "")),
        "hotel_name": hotel_name,
    }


@router.post("/accept-invite", response_model=LoginResponse)
async def accept_invite(payload: AcceptInviteRequest) -> LoginResponse:
    """Activate an invited account or complete a password reset from a single-use token."""
    _validate_password_strength(payload.password)
    db = db_manager.get_database()
    now = datetime.now(UTC)
    user_doc = await find_user_by_invite_token(db, payload.token)
    if user_doc is None or user_doc.get("status") == "deactivated":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This link has expired or has already been used. Ask your manager to resend.",
        )
    expires_at = user_doc.get("invite_expires_at")
    if isinstance(expires_at, datetime):
        exp_utc = expires_at.replace(tzinfo=UTC) if expires_at.tzinfo is None else expires_at
        if now > exp_utc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=(
                    "This link has expired or has already been used. Ask your manager to resend."
                ),
            )

    hotel_id = user_doc.get("hotel_id")
    if user_doc["role"] != "super_admin":
        hotel_doc = await get_hotel_by_id(db, str(hotel_id or ""))
        if hotel_doc is None or hotel_doc.get("status") != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Hotel access is currently suspended.",
            )

    purpose = user_doc.get("invite_purpose", "invite")
    await update_user_by_id(
        db,
        user_doc["_id"],
        {
            "password_hash": hash_password(payload.password),
            "status": "active",
            "active": True,
            "must_change_password": False,
            "invite_token": None,
            "invite_token_hash": None,
            "invite_purpose": None,
            "invite_expires_at": None,
        },
    )
    masked = mask_email(user_doc.get("email", ""))
    if hotel_id:
        tdb = tenant_db(db, hotel_id)
        if user_doc["role"] == "staff":
            await tdb["staff"].update_one(
                {"email": user_doc["email"]},
                {"$set": {"active": True}},
            )
        await record_audit_event(
            tdb,
            actor_id=str(user_doc["_id"]),
            actor_role=user_doc["role"],
            actor_type="user",
            action="password.reset" if purpose == "reset" else "invite.accepted",
            task_id=str(user_doc["_id"]),
            status_before="invited" if purpose != "reset" else "reset_pending",
            status_after="active",
            note=(
                f"{('Password reset completed' if purpose == 'reset' else 'Invite accepted')}"
                " by "
                f"{masked}"
            ),
        )
    else:
        await record_platform_audit(
            db,
            actor_id=str(user_doc["_id"]),
            actor_email=masked,
            action="password.reset" if purpose == "reset" else "invite.accepted",
            note=(
                f"{('Password reset completed' if purpose == 'reset' else 'Invite accepted')}"
                " by "
                f"{masked}"
            ),
        )

    token = create_access_token(
        user_id=str(user_doc["_id"]),
        role=user_doc["role"],
        hotel_id=hotel_id,
    )
    return LoginResponse(
        access_token=token,
        name=user_doc["name"],
        role=user_doc["role"],
        must_change_password=False,
    )


@router.post("/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest, request: Request) -> dict[str, str]:
    """Email a 1h password reset link; always returns an identical generic response."""
    client_ip = request.client.host if request.client else "unknown"
    email = payload.email.strip().lower()
    if _check_rate_limit(_ip_attempts, f"fp:{client_ip}") or _check_rate_limit(
        _code_attempts, f"fp:{email}"
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again in a minute.",
        )

    generic_msg = {
        "message": "If an account exists for that email, a password reset link has been sent."
    }
    db = db_manager.get_database()
    user_doc = await find_user_by_email(db, email)
    if (
        user_doc is None
        or user_doc.get("role") == "guest"
        or user_doc.get("status") == "deactivated"
    ):
        return generic_msg

    hotel_id = user_doc.get("hotel_id")
    hotel_name = "Tamam"
    hotel_slug: str | None = None
    if hotel_id:
        hotel_doc = await get_hotel_by_id(db, str(hotel_id))
        if hotel_doc is None or hotel_doc.get("status") != "active":
            return generic_msg
        hotel_name = hotel_doc.get("name", hotel_name)
        hotel_slug = hotel_doc.get("slug")

    now = datetime.now(UTC)
    raw_token, token_hash = generate_invite_token()
    await update_user_by_id(
        db,
        user_doc["_id"],
        {
            "invite_token_hash": token_hash,
            "invite_purpose": "reset",
            "invite_expires_at": now + timedelta(hours=1),
            "invite_sent_at": now,
            "email_status": "queued",
            "email_error": None,
        },
    )
    queue_invite_email(
        user_id=str(user_doc["_id"]),
        hotel_id=hotel_id,
        hotel_name=hotel_name,
        hotel_slug=hotel_slug,
        role=user_doc["role"],
        to_email=email,
        recipient_name=user_doc.get("name", ""),
        token=raw_token,
        expires_hours=1,
        purpose="reset",
    )
    return generic_msg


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
    scoped_hotel_id: str | None = None
    if payload.hotel_slug:
        hotel = await get_hotel_by_slug(db, payload.hotel_slug)
        if hotel is None or hotel.get("status") != "active":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=GENERIC_STAY_ERROR,
            )
        scoped_hotel_id = str(hotel["_id"])

    res_doc = None
    method = "code"

    if payload.token and payload.token.strip():
        method = "qr"
        parsed = verify_stay_qr_token(payload.token)
        if parsed is not None:
            res_id, stay_nonce = parsed
            candidate = await find_reservation_for_login(
                db, reservation_id=res_id, hotel_id=scoped_hotel_id
            )
            if candidate and candidate.get("stay_nonce") == stay_nonce:
                res_doc = candidate
    elif payload.booking_code and payload.last_name:
        normalized_last = payload.last_name.strip().lower()
        candidate = await find_reservation_for_login(
            db, booking_code=payload.booking_code, hotel_id=scoped_hotel_id
        )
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

    hotel_id = str(res_doc.get("hotel_id") or "")
    hotel_doc = await get_hotel_by_id(db, hotel_id)
    if hotel_doc is None or hotel_doc.get("status") != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_STAY_ERROR,
        )

    stay_expires_at = await reservation_expiry(
        tenant_db(db, hotel_id), res_doc, hotel_doc.get("timezone")
    )
    if datetime.now(UTC) > stay_expires_at:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_STAY_ERROR,
        )

    reservation_id = str(res_doc["_id"])
    stay_nonce = str(res_doc.get("stay_nonce") or reservation_id)
    token = create_stay_access_token(reservation_id, stay_nonce, stay_expires_at, hotel_id=hotel_id)

    await record_audit_event(
        tenant_db(db, hotel_id),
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
