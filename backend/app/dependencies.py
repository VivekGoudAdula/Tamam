"""FastAPI authentication, tenant isolation, and role-based authorization dependencies."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import jwt
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db import db_manager
from app.platform import find_user_by_id, get_hotel_by_id, resolve_hotel_modules
from app.schemas import Role, UserOut
from app.security import decode_access_token
from app.tenant import TenantDatabase, current_hotel_id, tenant_db

bearer_scheme = HTTPBearer(auto_error=False)
ACTIVE_STAY_STATUSES = {"upcoming", "arriving", "in_house", "departing"}


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    """Build a standard 401 Unauthorized exception."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def ensure_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes from MongoDB to UTC."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def compute_stay_expiry(
    check_out: datetime, zone: str | None = None, checkout_time: str | None = None
) -> datetime:
    """Public stays store a calendar date at UTC midnight, not a departure instant."""
    if checkout_time:
        try:
            hour, minute = map(int, checkout_time.split(":")[:2])
            check_out = check_out.replace(hour=hour, minute=minute, tzinfo=ZoneInfo(zone or "UTC"))
        except (ValueError, ZoneInfoNotFoundError):
            pass
    return ensure_utc(check_out) + timedelta(hours=2)


async def reservation_expiry(db: TenantDatabase, stay: dict, zone: str | None) -> datetime:
    if stay.get("source") != "public_booking":
        return compute_stay_expiry(stay["check_out"])
    profile = await db["settings"].find_one({"key": "hotel_profile"}) or {}
    return compute_stay_expiry(stay["check_out"], zone, profile.get("check_out_time") or "12:00")


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> UserOut:
    """Validate the Bearer JWT and bind hotel_id strictly from the signed token."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    try:
        payload = decode_access_token(credentials.credentials)
    except (jwt.PyJWTError, RuntimeError) as exc:
        raise _unauthorized("Invalid or expired token") from exc

    db = db_manager.get_database()
    token_hotel_id = payload.get("hotel_id")
    support_view = bool(payload.get("support_view", False))

    stay_id = payload.get("stay_id")
    if isinstance(stay_id, str):
        if not isinstance(token_hotel_id, str) or not token_hotel_id:
            raise _unauthorized("Invalid stay token")
        hotel_doc = await get_hotel_by_id(db, token_hotel_id)
        if hotel_doc is None or hotel_doc.get("status") != "active":
            raise _unauthorized("Hotel access is unavailable")
        try:
            res_oid = ObjectId(stay_id)
        except InvalidId as exc:
            raise _unauthorized("Invalid stay token") from exc

        tdb = tenant_db(db, token_hotel_id)
        res_doc = await tdb["reservations"].find_one({"_id": res_oid})
        if res_doc is None:
            raise _unauthorized("Stay not found")
        if res_doc.get("stay_nonce") != payload.get("stay_nonce"):
            raise _unauthorized("Stay session expired")
        if res_doc.get("status") not in ACTIVE_STAY_STATUSES:
            raise _unauthorized("Stay is not active")
        if datetime.now(UTC) > await reservation_expiry(tdb, res_doc, hotel_doc.get("timezone")):
            raise _unauthorized("Stay access has expired")

        current_hotel_id.set(token_hotel_id)
        return UserOut(
            id=str(res_doc["_id"]),
            name=res_doc["guest_name"],
            email=res_doc["guest_email"],
            role="guest",
            department=None,
            room=res_doc["room_number"],
            booking_code=res_doc.get("booking_code"),
            stay_status=res_doc.get("status"),
            hotel_id=token_hotel_id,
            hotel_name=hotel_doc["name"],
            hotel_timezone=hotel_doc.get("timezone"),
            modules=resolve_hotel_modules(hotel_doc),
        )

    user_id = payload.get("sub")
    if not isinstance(user_id, str):
        raise _unauthorized("Invalid token payload")

    user_doc = await find_user_by_id(db, user_id)
    if user_doc is None:
        raise _unauthorized("User not found")
    if user_doc.get("active") is False:
        raise _unauthorized("Account is deactivated")

    role = user_doc["role"]
    if role == "super_admin" and not support_view:
        current_hotel_id.set(None)
        return UserOut(
            id=str(user_doc["_id"]),
            name=user_doc["name"],
            email=user_doc["email"],
            role="super_admin",
            department=None,
            must_change_password=bool(user_doc.get("must_change_password", False)),
            hotel_id=None,
            hotel_name=None,
            support_view=False,
        )

    effective_hotel_id = token_hotel_id if support_view else user_doc.get("hotel_id")
    if (
        not isinstance(token_hotel_id, str)
        or not token_hotel_id
        or effective_hotel_id != token_hotel_id
    ):
        raise _unauthorized("Invalid hotel session")

    hotel_doc = await get_hotel_by_id(db, token_hotel_id)
    if hotel_doc is None or hotel_doc.get("status") != "active":
        raise _unauthorized("Hotel access is suspended")

    current_hotel_id.set(token_hotel_id)
    return UserOut(
        id=str(user_doc["_id"]),
        name=user_doc["name"],
        email=user_doc["email"],
        role="manager" if support_view else role,
        department=None if support_view else user_doc.get("department"),
        must_change_password=False
        if support_view
        else bool(user_doc.get("must_change_password", False)),
        hotel_id=token_hotel_id,
        hotel_name=hotel_doc["name"],
        hotel_timezone=hotel_doc.get("timezone"),
        hotel_currency=hotel_doc.get("currency"),
        support_view=support_view,
        modules=resolve_hotel_modules(hotel_doc),
    )


def require_role(*allowed_roles: Role) -> Callable[..., UserOut]:
    """Return a dependency that enforces the user holds one of allowed_roles."""

    async def role_checker(
        current_user: Annotated[UserOut, Depends(get_current_user)],
    ) -> UserOut:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this resource",
            )
        return current_user

    return role_checker


def get_user_tenant_db(current_user: UserOut) -> TenantDatabase:
    """Return a TenantDatabase bound strictly to the authenticated user's JWT hotel_id."""
    if not current_user.hotel_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No hotel context bound to session",
        )
    return tenant_db(db_manager.get_database(), current_user.hotel_id)


def ensure_not_support_view(current_user: UserOut) -> None:
    """Reject mutations when operating in read-only super_admin support view."""
    if current_user.support_view:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Support view is read-only",
        )
