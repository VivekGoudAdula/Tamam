"""Authentication endpoints for login and current-user lookup."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.config import get_settings
from app.db import db_manager
from app.dependencies import get_current_user
from app.schemas import DemoLoginRequest, LoginRequest, LoginResponse, UserOut
from app.security import create_access_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

DEMO_EMAILS = {
    "guest": "guest@tamam.hotel",
    "staff": "housekeeping@tamam.hotel",
    "manager": "manager@tamam.hotel",
}


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest) -> LoginResponse:
    """Authenticate a user by email and password and issue an 8-hour JWT."""
    normalized_email = payload.email.strip().lower()
    db = db_manager.get_database()
    user_doc = await db["users"].find_one({"email": normalized_email})

    if user_doc is None or not verify_password(payload.password, user_doc["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = create_access_token(user_id=str(user_doc["_id"]), role=user_doc["role"])
    return LoginResponse(
        access_token=token,
        name=user_doc["name"],
        role=user_doc["role"],
    )


@router.get("/me", response_model=UserOut)
async def read_current_user(
    current_user: Annotated[UserOut, Depends(get_current_user)],
) -> UserOut:
    """Return the authenticated user's profile without sensitive fields."""
    return current_user


@router.post("/demo-login", response_model=LoginResponse)
async def demo_login(payload: DemoLoginRequest) -> LoginResponse:
    """Issue a normal session token for a seeded demo role when DEMO_LOGIN_ENABLED=true."""
    if not get_settings().demo_login_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo login is disabled",
        )

    email = DEMO_EMAILS[payload.role]
    db = db_manager.get_database()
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
