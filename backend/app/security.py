"""Password hashing, JWT token, and stay-access token helpers."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt

from app.config import get_settings

JWT_ALGORITHM = "HS256"


def hash_invite_token(token: str) -> str:
    """Return SHA-256 hex digest of a single-use invite/reset token."""
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def generate_invite_token() -> tuple[str, str]:
    """Generate a random 32+ byte URL-safe token and its SHA-256 hash."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_invite_token(raw)


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(
    user_id: str,
    role: str,
    *,
    hotel_id: str | None = None,
    support_view: bool = False,
) -> str:
    """Create a signed JWT access token with an 8-hour expiration."""
    settings = get_settings()
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not configured.")

    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": user_id,
        "role": role,
        "hotel_id": hotel_id,
        "support_view": support_view,
        "iat": now,
        "exp": now + timedelta(hours=settings.jwt_expire_hours),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def create_stay_access_token(
    reservation_id: str,
    stay_nonce: str,
    stay_expires_at: datetime,
    *,
    hotel_id: str,
) -> str:
    """Create a signed JWT bound to a single reservation and hotel, expiring at check-out + 2h."""
    settings = get_settings()
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not configured.")

    now = datetime.now(UTC)
    session_cap = now + timedelta(hours=settings.jwt_expire_hours)
    exp = min(session_cap, stay_expires_at)
    payload: dict[str, Any] = {
        "sub": reservation_id,
        "stay_id": reservation_id,
        "stay_nonce": stay_nonce,
        "hotel_id": hotel_id,
        "role": "guest",
        "iat": now,
        "exp": exp,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def create_stay_qr_token(reservation_id: str, stay_nonce: str) -> str:
    """Create a compact HMAC-signed token for /s/<token> QR links."""
    settings = get_settings()
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not configured.")

    body = f"{reservation_id}.{stay_nonce}"
    sig = hmac.new(
        settings.jwt_secret.encode("utf-8"),
        body.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:24]
    return f"{body}.{sig}"


def verify_stay_qr_token(token: str) -> tuple[str, str] | None:
    """Verify a compact /s/<token> QR token and return (reservation_id, stay_nonce)."""
    settings = get_settings()
    if not settings.jwt_secret:
        return None

    parts = token.strip().split(".")
    if len(parts) != 3:
        return None
    reservation_id, stay_nonce, provided_sig = parts
    if not reservation_id or not stay_nonce or not provided_sig:
        return None

    body = f"{reservation_id}.{stay_nonce}"
    expected_sig = hmac.new(
        settings.jwt_secret.encode("utf-8"),
        body.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:24]
    if not hmac.compare_digest(expected_sig, provided_sig):
        return None
    return reservation_id, stay_nonce


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not configured.")

    return jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM])
