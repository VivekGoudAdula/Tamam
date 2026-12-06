"""Idempotent multi-tenancy migration: python -m app.migrate_multitenant."""

import asyncio

from app.config import get_settings
from app.db import DatabaseManager
from app.platform import (
    DEFAULT_HOTEL_NAME,
    DEFAULT_HOTEL_SLUG,
    create_hotel_record,
    ensure_all_indexes,
    get_hotel_by_slug,
)
from app.tenant import TENANT_COLLECTIONS


async def migrate() -> None:
    """Create Al Noor Grand Dubai hotel and stamp hotel_id onto all legacy tenant documents."""
    settings = get_settings()
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is required to run migration.")

    manager = DatabaseManager(mongodb_uri=settings.mongodb_uri, db_name=settings.db_name)
    manager.connect(timeout_ms=10000)
    try:
        db = manager.get_database()
        hotel = await get_hotel_by_slug(db, DEFAULT_HOTEL_SLUG)
        if hotel is None:
            created = await create_hotel_record(
                db,
                name=DEFAULT_HOTEL_NAME,
                slug=DEFAULT_HOTEL_SLUG,
                city="Dubai",
                country="UAE",
                timezone="Asia/Dubai",
                currency="AED",
                languages=["en", "ar", "hi", "ru"],
            )
            hotel_id = created["id"]
            print(f"Created default hotel '{DEFAULT_HOTEL_NAME}' ({hotel_id}).")
        else:
            hotel_id = str(hotel["_id"])
            print(f"Found existing hotel '{DEFAULT_HOTEL_NAME}' ({hotel_id}).")

        await ensure_all_indexes(db)

        print("\nCollection counts (missing hotel_id -> stamped):")
        for col_name in sorted(TENANT_COLLECTIONS):
            col = db[col_name]
            total_before = await col.count_documents({})
            if col_name == "users":
                missing_filter = {
                    "role": {"$ne": "super_admin"},
                    "$or": [{"hotel_id": {"$exists": False}}, {"hotel_id": None}],
                }
            else:
                missing_filter = {"$or": [{"hotel_id": {"$exists": False}}, {"hotel_id": None}]}

            missing_before = await col.count_documents(missing_filter)
            if missing_before > 0:
                await col.update_many(missing_filter, {"$set": {"hotel_id": hotel_id}})

            # Normalize legacy singleton keys on settings & sandbox_meta
            if col_name == "settings":
                await col.update_one(
                    {"_id": "app_settings", "key": {"$exists": False}},
                    {"$set": {"key": "app_settings"}},
                )
                await col.update_one(
                    {"_id": "department_capacities", "key": {"$exists": False}},
                    {"$set": {"key": "department_capacities"}},
                )
            elif col_name == "sandbox_meta":
                await col.update_one(
                    {"_id": "sandbox", "key": {"$exists": False}},
                    {"$set": {"key": "sandbox"}},
                )

            missing_after = await col.count_documents(missing_filter)
            total_after = await col.count_documents({})
            print(
                f"  {col_name:<22} before(total={total_before}, missing={missing_before}) "
                f"-> after(total={total_after}, missing={missing_after})"
            )

        await ensure_all_indexes(db)
        print("\nCompound tenant indexes ensured. Migration complete.")
    finally:
        await manager.close()


if __name__ == "__main__":
    asyncio.run(migrate())
