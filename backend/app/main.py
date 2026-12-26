"""FastAPI entrypoint for Tamam."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import AutoReconnect, ServerSelectionTimeoutError

from app.config import get_settings
from app.db import db_manager
from app.recovery import recovery_worker_loop
from app.routes import (
    auth,
    guest,
    hotel_setup,
    manager,
    platform,
    public,
    public_manager,
    roles,
    tasks,
    voice,
    webhooks,
)

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Validate required config, connect to MongoDB, start recovery worker, and clean up."""
    if not settings.jwt_secret.strip():
        raise RuntimeError("JWT_SECRET must be set and non-empty.")
    db_manager.connect()
    await db_manager.ensure_indexes()
    worker_task = asyncio.create_task(recovery_worker_loop())
    try:
        yield
    finally:
        worker_task.cancel()
        with suppress(asyncio.CancelledError):
            await worker_task
        await db_manager.close()


app = FastAPI(
    title="Tamam API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(roles.router)
app.include_router(tasks.router)
app.include_router(guest.router)
app.include_router(manager.router)
app.include_router(hotel_setup.router)
app.include_router(platform.router)
app.include_router(public.router)
app.include_router(public_manager.router)
app.include_router(voice.router)
app.include_router(webhooks.router)


@app.exception_handler(ServerSelectionTimeoutError)
@app.exception_handler(AutoReconnect)
async def mongo_unavailable_handler(_request: Request, _exc: Exception) -> JSONResponse:
    """Return a clean 503 response when MongoDB Atlas is temporarily unreachable."""
    return JSONResponse(
        status_code=503,
        content={
            ("detail"): (
                "Database temporarily unreachable. Please check your internet connection and retry."
            )
        },
    )


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Return service status, MongoDB Atlas connectivity, and UTC ISO timestamp."""
    is_connected = await db_manager.ping()
    return {
        "status": "ok",
        "db": "connected" if is_connected else "disconnected",
        "time": datetime.now(UTC).isoformat(),
    }
