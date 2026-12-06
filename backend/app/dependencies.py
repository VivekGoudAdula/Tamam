"""FastAPI authentication and role-based authorization dependencies."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db import db_manager
from app.schemas import Role, UserOut
from app.security import decode_access_token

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


def compute_stay_expiry(check_out: datetime) -> datetime:
    """Return stay access expiration timestamp (check-out + 2 hours)."""
    return ensure_utc(check_out) + timedelta(hours=2)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> UserOut:
    """Validate the Bearer JWT and load either a stay-bound guest or a staff/manager user."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    try:
        payload = decode_access_token(credentials.credentials)
    except (jwt.PyJWTError, RuntimeError) as exc:
        raise _unauthorized("Invalid or expired token") from exc

    db = db_manager.get_database()

    stay_id = payload.get("stay_id")
    if isinstance(stay_id, str):
        try:
            res_oid = ObjectId(stay_id)
        except InvalidId as exc:
            raise _unauthorized("Invalid stay token") from exc

        res_doc = await db["reservations"].find_one({"_id": res_oid})
        if res_doc is None:
            raise _unauthorized("Stay not found")
        if res_doc.get("stay_nonce") != payload.get("stay_nonce"):
            raise _unauthorized("Stay session expired")
        if res_doc.get("status") not in ACTIVE_STAY_STATUSES:
            raise _unauthorized("Stay is not active")

        if datetime.now(UTC) > compute_stay_expiry(res_doc["check_out"]):
            raise _unauthorized("Stay access has expired")

        return UserOut(
            id=str(res_doc["_id"]),
            name=res_doc["guest_name"],
            email=res_doc["guest_email"],
            role="guest",
            department=None,
            room=res_doc["room_number"],
            booking_code=res_doc.get("booking_code"),
            stay_status=res_doc.get("status"),
        )

    user_id = payload.get("sub")
    if not isinstance(user_id, str):
        raise _unauthorized("Invalid token payload")

    try:
        object_id = ObjectId(user_id)
    except InvalidId as exc:
        raise _unauthorized("Invalid token subject") from exc

    user_doc = await db["users"].find_one({"_id": object_id})
    if user_doc is None:
        raise _unauthorized("User not found")
    if user_doc.get("active") is False:
        raise _unauthorized("Account is deactivated")

    return UserOut(
        id=str(user_doc["_id"]),
        name=user_doc["name"],
        email=user_doc["email"],
        role=user_doc["role"],
        department=user_doc.get("department"),
        must_change_password=bool(user_doc.get("must_change_password", False)),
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
