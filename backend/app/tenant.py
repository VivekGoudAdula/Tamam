"""Tenant-scoped MongoDB data access layer enforcing hotel_id isolation on every query and write."""

from contextvars import ContextVar
from typing import Any

from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase

TENANT_COLLECTIONS: frozenset[str] = frozenset(
    {
        "rooms",
        "room_types",
        "guests",
        "reservations",
        "staff",
        "shifts",
        "restaurants",
        "slots",
        "inventory",
        "tasks",
        "audit_events",
        "approvals",
        "agent_runs",
        "chat_messages",
        "alerts",
        "security_events",
        "translations",
        "settings",
        "eval_runs",
        "users",
        "push_subscriptions",
        "staff_notifications",
        "sandbox_meta",
        "hotel_info",
        "public_leads",
        "concierge_sessions",
        "concierge_messages",
        "public_photos",
        "bookings",
        "payments",
        "email_events",
        "table_bookings",
        "feedback_requests",
        "stay_extensions",
        "voice_calls",
        "voice_outbox",
        "callback_requests",
        "do_not_call",
    }
)

current_hotel_id: ContextVar[str | None] = ContextVar("current_hotel_id", default=None)


def _scope_filter(hotel_id: str, filt: dict[str, Any] | None) -> dict[str, Any]:
    """Return a filter that strictly enforces hotel_id equality."""
    if not filt:
        return {"hotel_id": hotel_id}
    if "hotel_id" in filt:
        cleaned = {k: v for k, v in filt.items() if k != "hotel_id"}
        if not cleaned:
            return {"hotel_id": hotel_id}
        return {"$and": [cleaned, {"hotel_id": hotel_id}]}
    if "$and" in filt:
        return {**filt, "$and": [*filt["$and"], {"hotel_id": hotel_id}]}
    return {**filt, "hotel_id": hotel_id}


def _scope_upsert_update(hotel_id: str, update: dict[str, Any]) -> dict[str, Any]:
    """Ensure upsert operations stamp hotel_id on insert without conflicting with $set."""
    has_operator = any(k.startswith("$") for k in update)
    if not has_operator:
        return {**update, "hotel_id": hotel_id}
    set_doc = update.get("$set")
    if isinstance(set_doc, dict) and "hotel_id" in set_doc:
        return update
    on_insert = dict(update.get("$setOnInsert") or {})
    on_insert["hotel_id"] = hotel_id
    return {**update, "$setOnInsert": on_insert}


class TenantCollection:
    """Async collection wrapper that automatically scopes every operation to one hotel_id."""

    def __init__(self, collection: AsyncCollection, hotel_id: str) -> None:
        self._col = collection
        self._hotel_id = hotel_id

    def find(self, filter: dict[str, Any] | None = None, *args: Any, **kwargs: Any) -> Any:
        """Find documents scoped to hotel_id."""
        return self._col.find(_scope_filter(self._hotel_id, filter), *args, **kwargs)

    async def find_one(
        self, filter: dict[str, Any] | None = None, *args: Any, **kwargs: Any
    ) -> dict[str, Any] | None:
        """Find a single document scoped to hotel_id."""
        return await self._col.find_one(_scope_filter(self._hotel_id, filter), *args, **kwargs)

    async def count_documents(
        self, filter: dict[str, Any] | None = None, *args: Any, **kwargs: Any
    ) -> int:
        """Count documents scoped to hotel_id."""
        return int(
            await self._col.count_documents(_scope_filter(self._hotel_id, filter), *args, **kwargs)
        )

    async def distinct(
        self, key: str, filter: dict[str, Any] | None = None, *args: Any, **kwargs: Any
    ) -> list[Any]:
        """Return distinct values scoped to hotel_id."""
        return await self._col.distinct(key, _scope_filter(self._hotel_id, filter), *args, **kwargs)

    async def insert_one(self, document: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        """Insert one document stamped with hotel_id."""
        doc = {**document, "hotel_id": self._hotel_id}
        return await self._col.insert_one(doc, *args, **kwargs)

    async def insert_many(self, documents: list[dict[str, Any]], *args: Any, **kwargs: Any) -> Any:
        """Insert multiple documents, each stamped with hotel_id."""
        docs = [{**d, "hotel_id": self._hotel_id} for d in documents]
        return await self._col.insert_many(docs, *args, **kwargs)

    async def update_one(
        self, filter: dict[str, Any], update: dict[str, Any], *args: Any, **kwargs: Any
    ) -> Any:
        """Update one document scoped to hotel_id."""
        scoped_update = (
            _scope_upsert_update(self._hotel_id, update) if kwargs.get("upsert") else update
        )
        return await self._col.update_one(
            _scope_filter(self._hotel_id, filter), scoped_update, *args, **kwargs
        )

    async def update_many(
        self, filter: dict[str, Any], update: dict[str, Any], *args: Any, **kwargs: Any
    ) -> Any:
        """Update multiple documents scoped to hotel_id."""
        return await self._col.update_many(
            _scope_filter(self._hotel_id, filter), update, *args, **kwargs
        )

    async def find_one_and_update(
        self, filter: dict[str, Any], update: dict[str, Any], *args: Any, **kwargs: Any
    ) -> dict[str, Any] | None:
        """Atomically find and update one document scoped to hotel_id."""
        scoped_update = (
            _scope_upsert_update(self._hotel_id, update) if kwargs.get("upsert") else update
        )
        return await self._col.find_one_and_update(
            _scope_filter(self._hotel_id, filter), scoped_update, *args, **kwargs
        )

    async def delete_one(self, filter: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        """Delete one document scoped to hotel_id."""
        return await self._col.delete_one(_scope_filter(self._hotel_id, filter), *args, **kwargs)

    async def delete_many(
        self, filter: dict[str, Any] | None = None, *args: Any, **kwargs: Any
    ) -> Any:
        """Delete documents scoped to hotel_id."""
        return await self._col.delete_many(_scope_filter(self._hotel_id, filter), *args, **kwargs)

    async def aggregate(self, pipeline: list[dict[str, Any]], *args: Any, **kwargs: Any) -> Any:
        """Run an aggregation pipeline prepended with $match on hotel_id."""
        scoped_pipeline = [{"$match": {"hotel_id": self._hotel_id}}, *pipeline]
        return await self._col.aggregate(scoped_pipeline, *args, **kwargs)


class TenantDatabase:
    """Tenant-scoped database facade returning TenantCollection instances."""

    def __init__(self, db: AsyncDatabase, hotel_id: str) -> None:
        if not hotel_id or not isinstance(hotel_id, str):
            raise ValueError("A non-empty hotel_id is required for tenant_db.")
        self._db = db
        self.hotel_id = hotel_id

    def __getitem__(self, name: str) -> TenantCollection:
        if name not in TENANT_COLLECTIONS:
            raise ValueError(f"Collection '{name}' is not a tenant-scoped collection.")
        return TenantCollection(self._db[name], self.hotel_id)

    def gridfs_bucket(self, bucket_name: str = "room_photos") -> "TenantGridFS":
        """Return a tenant-scoped GridFS wrapper for binary assets."""
        return TenantGridFS(self._db, self.hotel_id, bucket_name=bucket_name)


class TenantGridFS:
    """Tenant-scoped AsyncGridFSBucket enforcing hotel_id in file metadata."""

    def __init__(
        self, db: AsyncDatabase, hotel_id: str, *, bucket_name: str = "room_photos"
    ) -> None:
        from gridfs.asynchronous import AsyncGridFSBucket

        self._db = db
        self._hotel_id = hotel_id
        self._bucket = AsyncGridFSBucket(db, bucket_name=bucket_name)

    async def upload_bytes(
        self,
        filename: str,
        data: bytes,
        *,
        content_type: str = "image/webp",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Upload bytes into GridFS with hotel_id stamped in metadata."""
        meta = {**(metadata or {}), "hotel_id": self._hotel_id, "content_type": content_type}
        file_id = await self._bucket.upload_from_stream(filename, data, metadata=meta)
        return str(file_id)

    async def download_bytes(self, file_id: str) -> tuple[bytes, str] | None:
        """Download bytes only if the GridFS file belongs to this hotel_id."""
        from bson import ObjectId
        from bson.errors import InvalidId

        try:
            oid = ObjectId(file_id)
        except InvalidId:
            return None
        from gridfs.errors import NoFile

        try:
            grid_out = await self._bucket.open_download_stream(oid)
        except NoFile:
            return None
        meta = grid_out.metadata or {}
        if meta.get("hotel_id") != self._hotel_id:
            return None
        data = await grid_out.read()
        return data, str(meta.get("content_type") or "image/webp")

    async def delete(self, file_id: str) -> bool:
        """Delete a GridFS file only if it belongs to this hotel_id."""
        from bson import ObjectId
        from bson.errors import InvalidId

        try:
            oid = ObjectId(file_id)
        except InvalidId:
            return False
        cursor = self._bucket.find({"_id": oid, "metadata.hotel_id": self._hotel_id})
        found = await cursor.to_list(length=1)
        if not found:
            return False
        await self._bucket.delete(oid)
        return True


def tenant_db(db: AsyncDatabase | TenantDatabase, hotel_id: str | None = None) -> TenantDatabase:
    """Return a TenantDatabase bound to hotel_id."""
    if isinstance(db, TenantDatabase):
        if hotel_id and db.hotel_id != hotel_id:
            return TenantDatabase(db._db, hotel_id)
        return db
    if not hotel_id:
        raise ValueError("hotel_id is required when creating tenant_db.")
    return TenantDatabase(db, hotel_id)
