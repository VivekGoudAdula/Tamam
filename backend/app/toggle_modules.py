"""CLI script to flip hotel module switches on or off without data loss (audited)."""

import argparse
import asyncio
from datetime import UTC, datetime

from app.db import db_manager
from app.platform import (
    DEFAULT_HOTEL_SLUG,
    get_hotel_by_slug,
    record_platform_audit,
    resolve_hotel_modules,
)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Toggle Tamam modules for a hotel slug.")
    parser.add_argument("--slug", default=DEFAULT_HOTEL_SLUG, help="Hotel slug")
    parser.add_argument("--enable-all", action="store_true", help="Enable all optional modules")
    parser.add_argument(
        "--disable-all", action="store_true", help="Disable all optional modules (core stays on)"
    )
    args = parser.parse_args()

    await db_manager.connect()
    try:
        db = db_manager.get_database()
        hotel = await get_hotel_by_slug(db, args.slug)
        if not hotel:
            raise SystemExit(f"Hotel '{args.slug}' not found.")
        before = resolve_hotel_modules(hotel)
        val = True if args.enable_all else (False if args.disable_all else True)
        new_modules = {
            "core": True,
            "booking": val,
            "tables": val,
            "feedback": val,
            "leads_concierge": val,
        }
        await db["hotels"].update_one(
            {"_id": hotel["_id"]},
            {"$set": {"modules": new_modules, "updated_at": datetime.now(UTC)}},
        )
        await record_platform_audit(
            db,
            actor_id="cli",
            actor_email="cli@tamam.hotel",
            action="platform.hotel_modules_updated",
            target_hotel_id=str(hotel["_id"]),
            note=f"CLI toggle ({args.slug}): {before} -> {new_modules}",
        )
        print(f"Updated {args.slug} modules: {new_modules}")
    finally:
        await db_manager.close()


if __name__ == "__main__":
    asyncio.run(main())
