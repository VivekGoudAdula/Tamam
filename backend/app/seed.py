"""Idempotent database seed script for Tamam Phase 1 users."""

import asyncio

from app.config import get_settings
from app.db import DatabaseManager
from app.security import hash_password

SEED_USERS = [
    {
        "name": "Layla Al Mansoori",
        "email": "guest@tamam.hotel",
        "role": "guest",
        "department": None,
    },
    {
        "name": "Tariq Hassan",
        "email": "housekeeping@tamam.hotel",
        "role": "staff",
        "department": "housekeeping",
    },
    {
        "name": "Omar Farooq",
        "email": "engineering@tamam.hotel",
        "role": "staff",
        "department": "engineering",
    },
    {
        "name": "Nadia Al Hashimi",
        "email": "manager@tamam.hotel",
        "role": "manager",
        "department": "front_desk",
    },
]


async def seed_users() -> None:
    """Create or update the 4 initial Phase 1 user accounts safely."""
    settings = get_settings()
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is required to run the seed script.")
    if not settings.seed_password:
        raise RuntimeError("SEED_PASSWORD is required to run the seed script.")

    manager = DatabaseManager(
        mongodb_uri=settings.mongodb_uri,
        db_name=settings.db_name,
    )
    manager.connect(timeout_ms=10000)
    try:
        db = manager.get_database()
        users = db["users"]
        await users.create_index("email", unique=True)

        password_hash = hash_password(settings.seed_password)
        for user in SEED_USERS:
            await users.update_one(
                {"email": user["email"]},
                {
                    "$set": {
                        "name": user["name"],
                        "email": user["email"],
                        "password_hash": password_hash,
                        "role": user["role"],
                        "department": user["department"],
                    }
                },
                upsert=True,
            )
        print(f"Seeded {len(SEED_USERS)} users in database '{settings.db_name}'.")
    finally:
        await manager.close()


if __name__ == "__main__":
    asyncio.run(seed_users())
