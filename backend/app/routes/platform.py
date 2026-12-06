"""Super-admin platform routes (/platform/*) and public hotel routes (/public/hotels/*)."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.db import db_manager
from app.dependencies import require_role
from app.platform import (
    compute_platform_overview,
    create_hotel_record,
    find_user_by_email,
    generate_unique_hotel_slug,
    get_default_demo_hotel,
    get_hotel_by_id,
    get_hotel_by_slug,
    list_all_hotels,
    list_platform_audit,
    list_platform_usage,
    record_platform_audit,
    serialize_hotel,
    update_hotel_record,
)
from app.schemas import (
    HotelCreateRequest,
    HotelUpdateRequest,
    ManagerCreateRequest,
    UserOut,
)
from app.security import create_access_token, hash_password
from app.task_service import parse_object_id
from app.tenant import tenant_db

router = APIRouter(tags=["platform"])

SuperAdminUser = Annotated[UserOut, Depends(require_role("super_admin"))]


async def _get_hotel_or_404(db: Any, hotel_id: str) -> dict[str, Any]:
    doc = await get_hotel_by_id(db, hotel_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotel not found")
    return doc


@router.get("/platform/overview")
async def platform_overview(_current_user: SuperAdminUser) -> dict[str, Any]:
    """Return platform-wide KPIs and per-hotel summary table."""
    db = db_manager.get_database()
    return await compute_platform_overview(db)


@router.get("/platform/hotels")
async def platform_list_hotels(_current_user: SuperAdminUser) -> list[dict[str, Any]]:
    """List all hotels on the platform."""
    db = db_manager.get_database()
    return await list_all_hotels(db)


@router.post("/platform/hotels", status_code=status.HTTP_201_CREATED)
async def platform_create_hotel(
    payload: HotelCreateRequest,
    current_user: SuperAdminUser,
) -> dict[str, Any]:
    """Create a new hotel tenant (empty or with seeded sample data)."""
    db = db_manager.get_database()
    if payload.slug:
        if await get_hotel_by_slug(db, payload.slug) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A hotel with this slug already exists",
            )
        slug = payload.slug
    else:
        slug = await generate_unique_hotel_slug(db, payload.name)

    hotel = await create_hotel_record(
        db,
        name=payload.name,
        slug=slug,
        city=payload.city,
        country=payload.country,
        timezone=payload.timezone,
        currency=payload.currency,
        languages=payload.languages,
    )
    hotel_id = hotel["id"]
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.hotel_created",
        target_hotel_id=hotel_id,
        note=f"Created hotel {hotel['name']} ({hotel['slug']})",
    )
    return hotel


@router.get("/platform/hotels/{hotel_id}")
async def platform_hotel_detail(
    hotel_id: str,
    _current_user: SuperAdminUser,
) -> dict[str, Any]:
    """Return hotel metadata, stats, managers, and usage."""
    db = db_manager.get_database()
    hotel_doc = await _get_hotel_or_404(db, hotel_id)
    tdb = tenant_db(db, hotel_id)

    managers: list[dict[str, Any]] = []
    async for m in tdb["users"].find(
        {"role": "manager"},
        {"name": 1, "email": 1, "active": 1, "must_change_password": 1, "created_at": 1},
    ):
        managers.append(
            {
                "id": str(m["_id"]),
                "name": m["name"],
                "email": m["email"],
                "active": m.get("active", True) is not False,
                "must_change_password": bool(m.get("must_change_password", False)),
            }
        )

    stats = {
        "rooms": await tdb["rooms"].count_documents({}),
        "staff": await tdb["staff"].count_documents({}),
        "stays": await tdb["reservations"].count_documents(
            {"status": {"$in": ["upcoming", "arriving", "in_house", "departing"]}}
        ),
        "tasks": await tdb["tasks"].count_documents({}),
        "emergencies": await tdb["alerts"].count_documents({}),
    }
    usage = await list_platform_usage(db)
    hotel_usage = next(
        (u for u in usage["by_hotel"] if u["hotel_id"] == hotel_id),
        {"llm_calls": 0, "total_tokens": 0, "prompt_tokens": 0, "completion_tokens": 0},
    )

    return {
        "hotel": serialize_hotel(hotel_doc),
        "stats": stats,
        "managers": managers,
        "usage": hotel_usage,
    }


@router.patch("/platform/hotels/{hotel_id}")
async def platform_update_hotel(
    hotel_id: str,
    payload: HotelUpdateRequest,
    current_user: SuperAdminUser,
) -> dict[str, Any]:
    """Edit hotel details."""
    db = db_manager.get_database()
    await _get_hotel_or_404(db, hotel_id)
    updates = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
    updated = await update_hotel_record(db, hotel_id, updates)
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.hotel_updated",
        target_hotel_id=hotel_id,
        note=f"Updated hotel fields: {', '.join(updates.keys()) or 'none'}",
    )
    return updated or {}


@router.post("/platform/hotels/{hotel_id}/suspend")
async def platform_suspend_hotel(
    hotel_id: str,
    current_user: SuperAdminUser,
) -> dict[str, Any]:
    """Suspend a hotel (skips recovery worker and blocks tenant logins)."""
    db = db_manager.get_database()
    hotel_doc = await _get_hotel_or_404(db, hotel_id)
    updated = await update_hotel_record(db, hotel_id, {"status": "suspended"})
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.hotel_suspended",
        target_hotel_id=hotel_id,
        note=f"Suspended hotel {hotel_doc['name']}",
    )
    return updated or {}


@router.post("/platform/hotels/{hotel_id}/reactivate")
async def platform_reactivate_hotel(
    hotel_id: str,
    current_user: SuperAdminUser,
) -> dict[str, Any]:
    """Reactivate a suspended hotel."""
    db = db_manager.get_database()
    hotel_doc = await _get_hotel_or_404(db, hotel_id)
    updated = await update_hotel_record(db, hotel_id, {"status": "active"})
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.hotel_reactivated",
        target_hotel_id=hotel_id,
        note=f"Reactivated hotel {hotel_doc['name']}",
    )
    return updated or {}


@router.post("/platform/hotels/{hotel_id}/managers", status_code=status.HTTP_201_CREATED)
async def platform_create_manager(
    hotel_id: str,
    payload: ManagerCreateRequest,
    current_user: SuperAdminUser,
) -> dict[str, Any]:
    """Add a manager belonging strictly to hotel_id with temp password or invite link."""
    db = db_manager.get_database()
    hotel_doc = await _get_hotel_or_404(db, hotel_id)
    email = payload.email.strip().lower()
    if await find_user_by_email(db, email) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    now = datetime.now(UTC)
    temp_password: str | None = None
    invite_token: str | None = None
    invite_expires_at: datetime | None = None

    if payload.access_mode == "invite_link":
        invite_token = secrets.token_urlsafe(24)
        invite_expires_at = now + timedelta(days=7)
        password_hash = hash_password(secrets.token_urlsafe(16))
    else:
        temp_password = payload.temp_password or f"Tm-{secrets.token_hex(4)}"
        password_hash = hash_password(temp_password)

    tdb = tenant_db(db, hotel_id)
    res = await tdb["users"].insert_one(
        {
            "name": payload.name.strip(),
            "email": email,
            "password_hash": password_hash,
            "role": "manager",
            "department": "front_desk",
            "active": True,
            "must_change_password": True,
            "invite_token": invite_token,
            "invite_expires_at": invite_expires_at,
            "created_at": now,
        }
    )
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.manager_created",
        target_hotel_id=hotel_id,
        note=f"Added manager {payload.name.strip()} ({email}) to {hotel_doc['name']}",
    )
    return {
        "id": str(res.inserted_id),
        "name": payload.name.strip(),
        "email": email,
        "temp_password": temp_password,
        "invite_path": f"/invite/{invite_token}" if invite_token else None,
    }


@router.post("/platform/hotels/{hotel_id}/managers/{manager_id}/deactivate")
async def platform_deactivate_manager(
    hotel_id: str,
    manager_id: str,
    current_user: SuperAdminUser,
) -> dict[str, bool]:
    """Deactivate a hotel's manager."""
    db = db_manager.get_database()
    await _get_hotel_or_404(db, hotel_id)
    oid = parse_object_id(manager_id, "Manager")
    tdb = tenant_db(db, hotel_id)
    res = await tdb["users"].update_one(
        {"_id": oid, "role": "manager"},
        {"$set": {"active": False}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Manager not found")
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.manager_deactivated",
        target_hotel_id=hotel_id,
        note=f"Deactivated manager {manager_id}",
    )
    return {"ok": True}


@router.post("/platform/hotels/{hotel_id}/managers/{manager_id}/reactivate")
async def platform_reactivate_manager(
    hotel_id: str,
    manager_id: str,
    current_user: SuperAdminUser,
) -> dict[str, bool]:
    """Reactivate a hotel's manager."""
    db = db_manager.get_database()
    await _get_hotel_or_404(db, hotel_id)
    oid = parse_object_id(manager_id, "Manager")
    tdb = tenant_db(db, hotel_id)
    res = await tdb["users"].update_one(
        {"_id": oid, "role": "manager"},
        {"$set": {"active": True}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Manager not found")
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.manager_reactivated",
        target_hotel_id=hotel_id,
        note=f"Reactivated manager {manager_id}",
    )
    return {"ok": True}


@router.post("/platform/hotels/{hotel_id}/managers/{manager_id}/reset-password")
async def platform_reset_manager_password(
    hotel_id: str,
    manager_id: str,
    current_user: SuperAdminUser,
) -> dict[str, str]:
    """Reset a manager's password with a new temporary password."""
    db = db_manager.get_database()
    await _get_hotel_or_404(db, hotel_id)
    oid = parse_object_id(manager_id, "Manager")
    tdb = tenant_db(db, hotel_id)
    temp_password = f"Tm-{secrets.token_hex(4)}"
    res = await tdb["users"].update_one(
        {"_id": oid, "role": "manager"},
        {
            "$set": {
                "password_hash": hash_password(temp_password),
                "must_change_password": True,
                "invite_token": None,
                "invite_expires_at": None,
            }
        },
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Manager not found")
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.manager_password_reset",
        target_hotel_id=hotel_id,
        note=f"Reset password for manager {manager_id}",
    )
    return {"temp_password": temp_password}


@router.post("/platform/hotels/{hotel_id}/support-session")
async def platform_open_support_session(
    hotel_id: str,
    current_user: SuperAdminUser,
) -> dict[str, Any]:
    """Issue a read-only support-view JWT for inspecting a hotel's manager dashboard."""
    db = db_manager.get_database()
    hotel_doc = await _get_hotel_or_404(db, hotel_id)
    if hotel_doc.get("status") != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Reactivate the hotel before opening support view",
        )
    token = create_access_token(
        user_id=current_user.id,
        role="manager",
        hotel_id=hotel_id,
        support_view=True,
    )
    await record_platform_audit(
        db,
        actor_id=current_user.id,
        actor_email=current_user.email,
        action="platform.support_view_opened",
        target_hotel_id=hotel_id,
        note=f"Opened read-only support view for {hotel_doc['name']}",
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "hotel": serialize_hotel(hotel_doc),
    }


@router.get("/platform/usage")
async def platform_usage(_current_user: SuperAdminUser) -> dict[str, Any]:
    """Return per-hotel and total LLM calls and token usage."""
    db = db_manager.get_database()
    return await list_platform_usage(db)


@router.get("/platform/audit")
async def platform_audit_log(
    _current_user: SuperAdminUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    """Return paged platform_audit entries."""
    db = db_manager.get_database()
    return await list_platform_audit(db, skip=skip, limit=limit)


# --- Public hotel endpoints (/public/hotels/{slug} & /public/scorecard) ---


@router.get("/public/hotels/{slug}")
async def public_hotel_info(slug: str) -> dict[str, Any]:
    """Return public metadata for a hotel by slug."""
    db = db_manager.get_database()
    doc = await get_hotel_by_slug(db, slug)
    if doc is None or doc.get("status") != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotel not found")
    return serialize_hotel(doc)


@router.get("/public/scorecard")
@router.get("/public/hotels/{slug}/scorecard")
async def public_hotel_scorecard(slug: str | None = None) -> dict[str, Any]:
    """Return aggregate-only stats from the latest completed evaluation run for a hotel."""
    try:
        db = db_manager.get_database()
        hotel_doc = (
            await get_hotel_by_slug(db, slug)
            if slug
            else await get_default_demo_hotel(db)
        )
        if hotel_doc is None:
            return {"available": False}
        tdb = tenant_db(db, str(hotel_doc["_id"]))
        run_doc = await tdb["eval_runs"].find_one(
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
