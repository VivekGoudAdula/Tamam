"""FastAPI authentication and role-based authorization dependencies."""

from collections.abc import Callable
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


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    """Build a standard 401 Unauthorized exception."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> UserOut:
    """Validate the Bearer JWT and load the corresponding user from MongoDB."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    try:
        payload = decode_access_token(credentials.credentials)
    except (jwt.PyJWTError, RuntimeError) as exc:
        raise _unauthorized("Invalid or expired token") from exc

    user_id = payload.get("sub")
    if not isinstance(user_id, str):
        raise _unauthorized("Invalid token payload")

    try:
        object_id = ObjectId(user_id)
    except InvalidId as exc:
        raise _unauthorized("Invalid token subject") from exc

    db = db_manager.get_database()
    user_doc = await db["users"].find_one({"_id": object_id})
    if user_doc is None:
        raise _unauthorized("User not found")

    return UserOut(
        id=str(user_doc["_id"]),
        name=user_doc["name"],
        email=user_doc["email"],
        role=user_doc["role"],
        department=user_doc.get("department"),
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
