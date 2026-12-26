"""Idempotent database seed script for platform super_admin."""

import asyncio
from datetime import UTC, datetime

from app.config import get_settings
from app.db import DatabaseManager
from app.platform import (
    ensure_all_indexes,
    find_user_by_email,
    record_platform_audit,
    update_user_by_id,
)
from app.security import hash_password


async def seed_users() -> None:
    """Ensure indexes and seed super_admin from SUPERADMIN_EMAIL / SUPERADMIN_PASSWORD."""
    settings = get_settings()
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is required to run the seed script.")
    if not settings.superadmin_email.strip() or not settings.superadmin_password.strip():
        raise RuntimeError(
            "SUPERADMIN_EMAIL and SUPERADMIN_PASSWORD are required to run the seed script."
        )

    manager = DatabaseManager(
        mongodb_uri=settings.mongodb_uri,
        db_name=settings.db_name,
    )
    manager.connect(timeout_ms=10000)
    try:
        db = manager.get_database()
        await ensure_all_indexes(db)

        sa_email = settings.superadmin_email.strip().lower()
        sa_hash = hash_password(settings.superadmin_password.strip())
        existing_sa = await find_user_by_email(db, sa_email)
        if existing_sa is None:
            res = await db["users"].insert_one(
                {
                    "name": "Platform Super Admin",
                    "email": sa_email,
                    "password_hash": sa_hash,
                    "role": "super_admin",
                    "department": None,
                    "hotel_id": None,
                    "active": True,
                    "must_change_password": False,
                    "created_at": datetime.now(UTC),
                }
            )
            await record_platform_audit(
                db,
                actor_id=str(res.inserted_id),
                actor_email=sa_email,
                action="platform.superadmin_seeded",
                note="Seeded super_admin from environment",
            )
        else:
            await update_user_by_id(
                db,
                existing_sa["_id"],
                {
                    "password_hash": sa_hash,
                    "role": "super_admin",
                    "hotel_id": None,
                    "active": True,
                },
            )
        print(f"Seeded super_admin ({sa_email}) in '{settings.db_name}'.")
    finally:
        await manager.close()


if __name__ == "__main__":
    asyncio.run(seed_users())
