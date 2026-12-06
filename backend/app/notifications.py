"""In-app & Web Push notification queue helpers for staff members."""

from datetime import UTC, datetime
from typing import Any, Literal

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.asynchronous.database import AsyncDatabase

NotificationKind = Literal["new_task", "reminder", "escalation"]


async def notify_staff(
    db: AsyncDatabase,
    staff_id: str | None,
    *,
    kind: NotificationKind,
    title: str,
    body: str,
    task_id: str,
) -> None:
    """Persist a staff notification for real-time delivery, sound/vibration, and push."""
    if not staff_id:
        return
    await db["staff_notifications"].insert_one(
        {
            "staff_id": staff_id,
            "kind": kind,
            "title": title,
            "body": body,
            "task_id": task_id,
            "read": False,
            "created_at": datetime.now(UTC),
        }
    )


async def list_staff_notifications(
    db: AsyncDatabase,
    staff_id: str,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Fetch the most recent notifications for a staff member."""
    cursor = (
        db["staff_notifications"]
        .find({"staff_id": staff_id})
        .sort("created_at", -1)
        .limit(limit)
    )
    items: list[dict[str, Any]] = []
    async for doc in cursor:
        items.append(
            {
                "id": str(doc["_id"]),
                "kind": doc.get("kind", "new_task"),
                "title": doc.get("title", ""),
                "body": doc.get("body", ""),
                "task_id": doc.get("task_id", ""),
                "read": bool(doc.get("read", False)),
                "created_at": doc["created_at"].isoformat(),
            }
        )
    return items


async def mark_notification_read(
    db: AsyncDatabase,
    staff_id: str,
    notification_id: str,
) -> bool:
    """Mark a single notification as read for the owning staff member."""
    try:
        oid = ObjectId(notification_id)
    except InvalidId:
        return False
    res = await db["staff_notifications"].update_one(
        {"_id": oid, "staff_id": staff_id},
        {"$set": {"read": True}},
    )
    return res.matched_count > 0
