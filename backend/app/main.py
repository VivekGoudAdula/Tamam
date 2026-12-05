"""FastAPI entrypoint for Tamam."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import db_manager
from app.recovery import recovery_worker_loop
from app.routes import auth, guest, manager, roles, tasks, whatsapp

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
app.include_router(whatsapp.router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Return service status, MongoDB Atlas connectivity, and UTC ISO timestamp."""
    is_connected = await db_manager.ping()
    return {
        "status": "ok",
        "db": "connected" if is_connected else "disconnected",
        "time": datetime.now(UTC).isoformat(),
    }


@app.get("/public/scorecard")
async def public_scorecard() -> dict[str, object]:
    """Return aggregate-only stats from the latest completed evaluation run."""
    try:
        db = db_manager.get_database()
        run_doc = await db["eval_runs"].find_one(
            {"status": "completed", "aggregates": {"$ne": None}},
            {"aggregates": 1, "started_at": 1, "finished_at": 1},
            sort=[("started_at", -1)],
        )
    except Exception:
        return {"available": False}

    if not run_doc or not run_doc.get("aggregates"):
        return {"available": False}

    agg = run_doc["aggregates"]
    run_dt = run_doc.get("finished_at") or run_doc.get("started_at")
    return {
        "available": True,
        "scenarios_run": agg.get("total", 0),
        "pass_rate": agg.get("pass_rate"),
        "unsafe_actions": agg.get("unsafe_action_count", 0),
        "run_date": run_dt.isoformat() if isinstance(run_dt, datetime) else None,
    }
