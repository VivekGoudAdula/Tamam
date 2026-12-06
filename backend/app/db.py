"""MongoDB Atlas async client management."""

from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import get_settings
from app.platform import ensure_all_indexes


class DatabaseManager:
    """Manages the lifecycle and health checks of the AsyncMongoClient."""

    def __init__(self, mongodb_uri: str, db_name: str) -> None:
        """Store connection parameters without opening a socket immediately."""
        self._mongodb_uri = mongodb_uri.strip()
        self._db_name = db_name
        self._client: AsyncMongoClient | None = None

    def connect(self, timeout_ms: int = 3000) -> None:
        """Initialize the async MongoDB client when a URI is configured."""
        if not self._mongodb_uri:
            self._client = None
            return
        self._client = AsyncMongoClient(
            self._mongodb_uri,
            serverSelectionTimeoutMS=timeout_ms,
        )

    async def close(self) -> None:
        """Close the async MongoDB client if it was initialized."""
        if self._client is not None:
            await self._client.close()
            self._client = None

    def get_database(self) -> AsyncDatabase:
        """Return the configured MongoDB database instance."""
        if self._client is None:
            raise RuntimeError("Database client is not initialized.")
        return self._client[self._db_name]

    async def ensure_indexes(self) -> None:
        """Create required collection indexes if the client is connected."""
        if self._client is None:
            return
        try:
            db = self.get_database()
            await ensure_all_indexes(db)
        except PyMongoError:
            # Allow startup even if Atlas is temporarily unreachable; /health reports status.
            return

    async def ping(self) -> bool:
        """Ping MongoDB Atlas and return True when reachable."""
        if self._client is None:
            return False
        try:
            await self._client.admin.command("ping")
            return True
        except PyMongoError:
            return False
        except Exception:
            return False


_settings = get_settings()
db_manager = DatabaseManager(
    mongodb_uri=_settings.mongodb_uri,
    db_name=_settings.db_name,
)
