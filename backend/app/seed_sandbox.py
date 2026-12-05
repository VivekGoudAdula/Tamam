"""Idempotent CLI command to reset and seed sandbox hotel data."""

import asyncio

from app.config import get_settings
from app.db import DatabaseManager
from app.sandbox import reset_sandbox_data


async def run_seed_sandbox() -> None:
    """Connect to MongoDB Atlas and reset all sandbox hotel collections."""
    settings = get_settings()
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is required to run the sandbox seed.")

    manager = DatabaseManager(
        mongodb_uri=settings.mongodb_uri,
        db_name=settings.db_name,
    )
    manager.connect(timeout_ms=10000)
    try:
        db = manager.get_database()
        result = await reset_sandbox_data(db)
        print(f"Seeded {result['hotel_name']} at {result['last_reset']}: {result['counts']}")
    finally:
        await manager.close()


if __name__ == "__main__":
    asyncio.run(run_seed_sandbox())
