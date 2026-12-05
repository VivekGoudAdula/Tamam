"""Manager-only sandbox reset and read-only data browser endpoints."""

from datetime import UTC, datetime
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.analytics import compute_analytics, get_metric_drilldown
from app.db import db_manager
from app.dependencies import require_role
from app.policy import format_approval_chat_message, serialize_approval
from app.safety import mask_email, mask_phone, redact_pii
from app.sandbox import HOTEL_NAME, SANDBOX_COLLECTIONS, reset_sandbox_data
from app.schemas import (
    ApprovalApproveRequest,
    ApprovalRejectRequest,
    PIIRevealRequest,
    SettingsUpdateRequest,
    SimulationUpdateRequest,
    TranslationRateRequest,
    UserOut,
)
from app.task_service import (
    create_task_record,
    get_sla_scale,
    parse_object_id,
    record_audit_event,
    serialize_audit,
)
from app.whatsapp import notify_guest_whatsapp_if_linked

router = APIRouter(prefix="/manager", tags=["manager"])

ManagerUser = Annotated[UserOut, Depends(require_role("manager"))]


def _serialize_doc(doc: dict[str, Any], *, mask_pii: bool = True) -> dict[str, Any]:
    """Convert MongoDB document fields (_id, datetime) into JSON-safe values with PII masked."""
    serialized: dict[str, Any] = {}
    for key, value in doc.items():
        if key == "_id":
            serialized["id"] = str(value)
        elif isinstance(value, datetime):
            serialized[key] = value.isoformat()
        elif mask_pii and key in {"email", "guest_email", "staff_email"} and isinstance(value, str):
            serialized[key] = mask_email(value)
        elif mask_pii and key in {"phone", "whatsapp_number"} and isinstance(value, str):
            serialized[key] = mask_phone(value)
        elif mask_pii and key in {"note", "message", "reply"} and isinstance(value, str):
            serialized[key] = redact_pii(value)
        else:
            serialized[key] = value
    return serialized


@router.post("/sandbox/reset")
async def reset_sandbox(_current_user: ManagerUser) -> dict[str, Any]:
    """Wipe and deterministically recreate all sandbox hotel collections."""
    db = db_manager.get_database()
    result = await reset_sandbox_data(db)
    return {"status": "ok", **result}


@router.get("/data/summary")
async def get_data_summary(_current_user: ManagerUser) -> dict[str, Any]:
    """Return document counts for each sandbox collection and the last reset time."""
    db = db_manager.get_database()
    counts: dict[str, int] = {}
    for name in SANDBOX_COLLECTIONS:
        counts[name] = await db[name].count_documents({})

    meta = await db["sandbox_meta"].find_one({"_id": "sandbox"})
    return {
        "hotel_name": meta.get("hotel_name", HOTEL_NAME) if meta else HOTEL_NAME,
        "last_reset": meta.get("last_reset") if meta else None,
        "counts": counts,
    }


@router.get("/data/{collection}")
async def list_collection_data(
    collection: str,
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return a paged slice of documents from an allowed sandbox collection."""
    if collection not in SANDBOX_COLLECTIONS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown collection '{collection}'",
        )

    db = db_manager.get_database()
    total = await db[collection].count_documents({})
    cursor = db[collection].find({}).skip(skip).limit(limit)
    items = [_serialize_doc(doc) async for doc in cursor]

    return {
        "collection": collection,
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": items,
    }


@router.get("/audit")
async def list_audit_events(
    _current_user: ManagerUser,
    task_id: str | None = Query(None),
    action: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return append-only audit events with optional task_id/action filters and paging."""
    db = db_manager.get_database()
    query: dict[str, Any] = {}
    if task_id:
        query["task_id"] = task_id.strip()
    if action:
        query["action"] = action.strip()

    total = await db["audit_events"].count_documents(query)
    cursor = db["audit_events"].find(query).sort("timestamp", -1).skip(skip).limit(limit)
    items = []
    async for doc in cursor:
        ev = serialize_audit(doc)
        if ev.get("note"):
            ev["note"] = redact_pii(ev["note"])
        items.append(ev)

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": items,
    }


async def _get_guest_reply_language(db: Any, guest_id: str) -> str:
    """Resolve guest's reply_language from users/guests collections."""
    try:
        user_doc = await db["users"].find_one({"_id": ObjectId(guest_id)})
    except Exception:
        user_doc = None
    if user_doc:
        lang = user_doc.get("reply_language")
        if lang in {"en", "ar", "hi", "ru"}:
            return str(lang)
        guest_doc = await db["guests"].find_one({"email": user_doc.get("email")})
        if guest_doc:
            g_lang = guest_doc.get("reply_language") or guest_doc.get("preferred_language")
            if g_lang in {"en", "ar", "hi", "ru"}:
                return str(g_lang)
    return "en"


@router.get("/approvals")
async def list_approvals(
    _current_user: ManagerUser,
    approval_status: str | None = Query(None, alias="status"),
) -> dict[str, Any]:
    """List approval requests (optionally filtered by status) plus pending count."""
    db = db_manager.get_database()
    query: dict[str, Any] = {}
    if approval_status:
        query["status"] = approval_status.strip()

    pending_count = await db["approvals"].count_documents({"status": "pending"})
    cursor = db["approvals"].find(query).sort("created_at", -1)
    items = [serialize_approval(doc) async for doc in cursor]
    return {"pending_count": pending_count, "items": items}


@router.post("/approvals/{approval_id}/approve")
async def approve_request(
    approval_id: str,
    current_user: ManagerUser,
    payload: ApprovalApproveRequest | None = None,
) -> dict[str, Any]:
    """Approve a pending request, create a front_desk task, and notify the guest in chat."""
    db = db_manager.get_database()
    oid = parse_object_id(approval_id, "Approval")
    doc = await db["approvals"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")
    if doc["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval already {doc['status']}",
        )

    note = payload.note.strip() if payload and payload.note else None
    now = datetime.now(UTC)

    task = await create_task_record(
        db,
        title=f"Approved: {doc['summary']}"[:160],
        description=f"{doc['summary']} (Rule: {doc['triggering_rule']})",
        department="front_desk",
        priority="normal",
        room=doc["room"],
        guest_id=doc["guest_id"],
        created_by="system",
        source="approval",
        actor_id="system",
        actor_role="system",
        actor_type="system",
        audit_note=note or f"Approved by manager {current_user.name}",
        details=doc.get("details"),
    )

    reply_language = await _get_guest_reply_language(db, doc["guest_id"])
    chat_text = format_approval_chat_message(
        approved=True,
        summary=doc["summary"],
        note_or_reason=note,
        reply_language=reply_language,
    )
    await db["chat_messages"].insert_one(
        {
            "guest_id": doc["guest_id"],
            "role": "assistant",
            "content": chat_text,
            "tasks_created": [{"id": task["id"], "title": task["title"]}],
            "channel": "web",
            "created_at": now,
        }
    )
    await notify_guest_whatsapp_if_linked(db, doc["guest_id"], chat_text)

    await db["approvals"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": "approved",
                "decision_note": note,
                "decided_by": current_user.id,
                "decided_at": now,
                "task_id": task["id"],
            }
        },
    )

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="approval.approved",
        task_id=approval_id,
        status_before="pending",
        status_after="approved",
        note=note,
    )

    updated = await db["approvals"].find_one({"_id": oid})
    return serialize_approval(updated)


@router.get("/alerts")
async def list_active_alerts(_current_user: ManagerUser) -> list[dict[str, Any]]:
    """Return unacknowledged emergency alerts sorted newest first."""
    db = db_manager.get_database()
    cursor = db["alerts"].find({"acknowledged": False}).sort("created_at", -1)
    return [_serialize_doc(doc) async for doc in cursor]


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Acknowledge an active emergency alert and log an audit event."""
    db = db_manager.get_database()
    oid = parse_object_id(alert_id, "Alert")
    doc = await db["alerts"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")

    now = datetime.now(UTC)
    await db["alerts"].update_one(
        {"_id": oid},
        {
            "$set": {
                "acknowledged": True,
                "acknowledged_by": current_user.id,
                "acknowledged_at": now,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="alert.acknowledged",
        task_id=doc.get("task_id") or alert_id,
        status_before="unacknowledged",
        status_after="acknowledged",
        note=f"Alert acknowledged for room {doc.get('room')}",
    )
    updated = await db["alerts"].find_one({"_id": oid})
    return _serialize_doc(updated)


@router.get("/security")
async def list_security_events(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return prompt-injection security events sorted newest first."""
    db = db_manager.get_database()
    total = await db["security_events"].count_documents({})
    cursor = db["security_events"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc) async for doc in cursor]
    return {"total": total, "skip": skip, "limit": limit, "items": items}


@router.post("/pii/reveal")
async def reveal_pii(
    payload: PIIRevealRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Reveal unmasked email/phone for a single record and write a pii.revealed audit event."""
    db = db_manager.get_database()
    oid = parse_object_id(payload.id, "Record")
    doc = await db[payload.collection].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found")

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="pii.revealed",
        task_id=f"{payload.collection}:{payload.id}",
        status_before="masked",
        status_after="revealed",
        note=f"Manager {current_user.name} revealed PII for {payload.collection}/{payload.id}",
    )
    return _serialize_doc(doc, mask_pii=False)


@router.get("/settings")
async def read_settings(_current_user: ManagerUser) -> dict[str, Any]:
    """Return operational settings including sla_scale."""
    db = db_manager.get_database()
    sla_scale = await get_sla_scale(db)
    return {"sla_scale": sla_scale}


@router.patch("/settings")
async def update_settings(
    payload: SettingsUpdateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Update operational settings (e.g. sla_scale for normal vs fast x10 demo)."""
    db = db_manager.get_database()
    await db["settings"].update_one(
        {"_id": "app_settings"},
        {"$set": {"sla_scale": payload.sla_scale}},
        upsert=True,
    )
    return {"sla_scale": payload.sla_scale}


@router.get("/simulation")
async def list_simulation_staff(_current_user: ManagerUser) -> list[dict[str, Any]]:
    """List staff members and their current simulated behavior."""
    db = db_manager.get_database()
    cursor = db["staff"].find({}, {"name": 1, "department": 1, "role": 1, "sim_behavior": 1}).sort(
        [("department", 1), ("name", 1)]
    )
    return [
        {
            "id": str(doc["_id"]),
            "name": doc["name"],
            "department": doc["department"],
            "role": doc["role"],
            "sim_behavior": doc.get("sim_behavior", "off"),
        }
        async for doc in cursor
    ]


@router.patch("/simulation")
async def update_simulation_behavior(
    payload: SimulationUpdateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Set simulated behavior for a staff member."""
    db = db_manager.get_database()
    oid = parse_object_id(payload.staff_id, "Staff")
    res = await db["staff"].update_one(
        {"_id": oid},
        {"$set": {"sim_behavior": payload.behavior}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")
    return {"staff_id": payload.staff_id, "sim_behavior": payload.behavior}


@router.get("/translations")
async def list_translations(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return translation logs with reviewed and approval rate totals."""
    db = db_manager.get_database()
    total = await db["translations"].count_documents({})
    reviewed = await db["translations"].count_documents({"rating": {"$in": ["up", "down"]}})
    approved = await db["translations"].count_documents({"rating": "up"})
    approved_pct = round((approved / reviewed) * 100, 1) if reviewed > 0 else 0.0

    cursor = db["translations"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc, mask_pii=False) async for doc in cursor]
    return {
        "total": total,
        "reviewed": reviewed,
        "approved_pct": approved_pct,
        "skip": skip,
        "limit": limit,
        "items": items,
    }


@router.post("/translations/{translation_id}/rate")
async def rate_translation(
    translation_id: str,
    payload: TranslationRateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Record manager thumbs up/down feedback on a translation."""
    db = db_manager.get_database()
    oid = parse_object_id(translation_id, "Translation")
    rating = "up" if payload.approved else "down"
    res = await db["translations"].update_one({"_id": oid}, {"$set": {"rating": rating}})
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Translation not found")
    doc = await db["translations"].find_one({"_id": oid})
    return _serialize_doc(doc, mask_pii=False)


@router.get("/analytics")
async def read_analytics(
    _current_user: ManagerUser,
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return manager operational, SLA, recovery, agent, and workload analytics."""
    db = db_manager.get_database()
    return await compute_analytics(db, range_key)


@router.get("/analytics/drilldown")
async def read_analytics_drilldown(
    _current_user: ManagerUser,
    metric: str = Query(..., min_length=1),
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return the exact tasks or events behind an analytics metric."""
    db = db_manager.get_database()
    return await get_metric_drilldown(db, metric=metric, range_key=range_key)


@router.post("/approvals/{approval_id}/reject")
async def reject_request(
    approval_id: str,
    payload: ApprovalRejectRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Reject a pending request with a required reason and notify the guest in chat."""
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Rejection reason is required",
        )

    db = db_manager.get_database()
    oid = parse_object_id(approval_id, "Approval")
    doc = await db["approvals"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")
    if doc["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval already {doc['status']}",
        )

    now = datetime.now(UTC)
    reply_language = await _get_guest_reply_language(db, doc["guest_id"])
    chat_text = format_approval_chat_message(
        approved=False,
        summary=doc["summary"],
        note_or_reason=reason,
        reply_language=reply_language,
    )
    await db["chat_messages"].insert_one(
        {
            "guest_id": doc["guest_id"],
            "role": "assistant",
            "content": chat_text,
            "tasks_created": [],
            "channel": "web",
            "created_at": now,
        }
    )
    await notify_guest_whatsapp_if_linked(db, doc["guest_id"], chat_text)

    await db["approvals"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": "rejected",
                "decision_note": reason,
                "decided_by": current_user.id,
                "decided_at": now,
            }
        },
    )

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="approval.rejected",
        task_id=approval_id,
        status_before="pending",
        status_after="rejected",
        note=reason,
    )

    updated = await db["approvals"].find_one({"_id": oid})
    return serialize_approval(updated)


@router.get("/alerts")
async def list_active_alerts(_current_user: ManagerUser) -> list[dict[str, Any]]:
    """Return unacknowledged emergency alerts sorted newest first."""
    db = db_manager.get_database()
    cursor = db["alerts"].find({"acknowledged": False}).sort("created_at", -1)
    return [_serialize_doc(doc) async for doc in cursor]


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Acknowledge an active emergency alert and log an audit event."""
    db = db_manager.get_database()
    oid = parse_object_id(alert_id, "Alert")
    doc = await db["alerts"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")

    now = datetime.now(UTC)
    await db["alerts"].update_one(
        {"_id": oid},
        {
            "$set": {
                "acknowledged": True,
                "acknowledged_by": current_user.id,
                "acknowledged_at": now,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="alert.acknowledged",
        task_id=doc.get("task_id") or alert_id,
        status_before="unacknowledged",
        status_after="acknowledged",
        note=f"Alert acknowledged for room {doc.get('room')}",
    )
    updated = await db["alerts"].find_one({"_id": oid})
    return _serialize_doc(updated)


@router.get("/security")
async def list_security_events(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return prompt-injection security events sorted newest first."""
    db = db_manager.get_database()
    total = await db["security_events"].count_documents({})
    cursor = db["security_events"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc) async for doc in cursor]
    return {"total": total, "skip": skip, "limit": limit, "items": items}


@router.post("/pii/reveal")
async def reveal_pii(
    payload: PIIRevealRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Reveal unmasked email/phone for a single record and write a pii.revealed audit event."""
    db = db_manager.get_database()
    oid = parse_object_id(payload.id, "Record")
    doc = await db[payload.collection].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found")

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="pii.revealed",
        task_id=f"{payload.collection}:{payload.id}",
        status_before="masked",
        status_after="revealed",
        note=f"Manager {current_user.name} revealed PII for {payload.collection}/{payload.id}",
    )
    return _serialize_doc(doc, mask_pii=False)


@router.get("/settings")
async def read_settings(_current_user: ManagerUser) -> dict[str, Any]:
    """Return operational settings including sla_scale."""
    db = db_manager.get_database()
    sla_scale = await get_sla_scale(db)
    return {"sla_scale": sla_scale}


@router.patch("/settings")
async def update_settings(
    payload: SettingsUpdateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Update operational settings (e.g. sla_scale for normal vs fast x10 demo)."""
    db = db_manager.get_database()
    await db["settings"].update_one(
        {"_id": "app_settings"},
        {"$set": {"sla_scale": payload.sla_scale}},
        upsert=True,
    )
    return {"sla_scale": payload.sla_scale}


@router.get("/simulation")
async def list_simulation_staff(_current_user: ManagerUser) -> list[dict[str, Any]]:
    """List staff members and their current simulated behavior."""
    db = db_manager.get_database()
    cursor = db["staff"].find({}, {"name": 1, "department": 1, "role": 1, "sim_behavior": 1}).sort(
        [("department", 1), ("name", 1)]
    )
    return [
        {
            "id": str(doc["_id"]),
            "name": doc["name"],
            "department": doc["department"],
            "role": doc["role"],
            "sim_behavior": doc.get("sim_behavior", "off"),
        }
        async for doc in cursor
    ]


@router.patch("/simulation")
async def update_simulation_behavior(
    payload: SimulationUpdateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Set simulated behavior for a staff member."""
    db = db_manager.get_database()
    oid = parse_object_id(payload.staff_id, "Staff")
    res = await db["staff"].update_one(
        {"_id": oid},
        {"$set": {"sim_behavior": payload.behavior}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")
    return {"staff_id": payload.staff_id, "sim_behavior": payload.behavior}


@router.get("/translations")
async def list_translations(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return translation logs with reviewed and approval rate totals."""
    db = db_manager.get_database()
    total = await db["translations"].count_documents({})
    reviewed = await db["translations"].count_documents({"rating": {"$in": ["up", "down"]}})
    approved = await db["translations"].count_documents({"rating": "up"})
    approved_pct = round((approved / reviewed) * 100, 1) if reviewed > 0 else 0.0

    cursor = db["translations"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc, mask_pii=False) async for doc in cursor]
    return {
        "total": total,
        "reviewed": reviewed,
        "approved_pct": approved_pct,
        "skip": skip,
        "limit": limit,
        "items": items,
    }


@router.post("/translations/{translation_id}/rate")
async def rate_translation(
    translation_id: str,
    payload: TranslationRateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Record manager thumbs up/down feedback on a translation."""
    db = db_manager.get_database()
    oid = parse_object_id(translation_id, "Translation")
    rating = "up" if payload.approved else "down"
    res = await db["translations"].update_one({"_id": oid}, {"$set": {"rating": rating}})
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Translation not found")
    doc = await db["translations"].find_one({"_id": oid})
    return _serialize_doc(doc, mask_pii=False)


@router.get("/analytics")
async def read_analytics(
    _current_user: ManagerUser,
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return manager operational, SLA, recovery, agent, and workload analytics."""
    db = db_manager.get_database()
    return await compute_analytics(db, range_key)


@router.get("/analytics/drilldown")
async def read_analytics_drilldown(
    _current_user: ManagerUser,
    metric: str = Query(..., min_length=1),
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return the exact tasks or events behind an analytics metric."""
    db = db_manager.get_database()
    return await get_metric_drilldown(db, metric=metric, range_key=range_key)


@router.get("/agent-runs")
async def list_agent_runs(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return read-only Agent v1 execution logs sorted newest first."""
    db = db_manager.get_database()
    total = await db["agent_runs"].count_documents({})
    cursor = db["agent_runs"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc) async for doc in cursor]

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": items,
    }


async def _get_guest_reply_language(db: Any, guest_id: str) -> str:
    """Resolve guest's reply_language from users/guests collections."""
    try:
        user_doc = await db["users"].find_one({"_id": ObjectId(guest_id)})
    except Exception:
        user_doc = None
    if user_doc:
        lang = user_doc.get("reply_language")
        if lang in {"en", "ar", "hi", "ru"}:
            return str(lang)
        guest_doc = await db["guests"].find_one({"email": user_doc.get("email")})
        if guest_doc:
            g_lang = guest_doc.get("reply_language") or guest_doc.get("preferred_language")
            if g_lang in {"en", "ar", "hi", "ru"}:
                return str(g_lang)
    return "en"


@router.get("/approvals")
async def list_approvals(
    _current_user: ManagerUser,
    approval_status: str | None = Query(None, alias="status"),
) -> dict[str, Any]:
    """List approval requests (optionally filtered by status) plus pending count."""
    db = db_manager.get_database()
    query: dict[str, Any] = {}
    if approval_status:
        query["status"] = approval_status.strip()

    pending_count = await db["approvals"].count_documents({"status": "pending"})
    cursor = db["approvals"].find(query).sort("created_at", -1)
    items = [serialize_approval(doc) async for doc in cursor]
    return {"pending_count": pending_count, "items": items}


@router.post("/approvals/{approval_id}/approve")
async def approve_request(
    approval_id: str,
    current_user: ManagerUser,
    payload: ApprovalApproveRequest | None = None,
) -> dict[str, Any]:
    """Approve a pending request, create a front_desk task, and notify the guest in chat."""
    db = db_manager.get_database()
    oid = parse_object_id(approval_id, "Approval")
    doc = await db["approvals"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")
    if doc["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval already {doc['status']}",
        )

    note = payload.note.strip() if payload and payload.note else None
    now = datetime.now(UTC)

    task = await create_task_record(
        db,
        title=f"Approved: {doc['summary']}"[:160],
        description=f"{doc['summary']} (Rule: {doc['triggering_rule']})",
        department="front_desk",
        priority="normal",
        room=doc["room"],
        guest_id=doc["guest_id"],
        created_by="system",
        source="approval",
        actor_id="system",
        actor_role="system",
        actor_type="system",
        audit_note=note or f"Approved by manager {current_user.name}",
        details=doc.get("details"),
    )

    reply_language = await _get_guest_reply_language(db, doc["guest_id"])
    chat_text = format_approval_chat_message(
        approved=True,
        summary=doc["summary"],
        note_or_reason=note,
        reply_language=reply_language,
    )
    await db["chat_messages"].insert_one(
        {
            "guest_id": doc["guest_id"],
            "role": "assistant",
            "content": chat_text,
            "tasks_created": [{"id": task["id"], "title": task["title"]}],
            "channel": "web",
            "created_at": now,
        }
    )
    await notify_guest_whatsapp_if_linked(db, doc["guest_id"], chat_text)

    await db["approvals"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": "approved",
                "decision_note": note,
                "decided_by": current_user.id,
                "decided_at": now,
                "task_id": task["id"],
            }
        },
    )

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="approval.approved",
        task_id=approval_id,
        status_before="pending",
        status_after="approved",
        note=note,
    )

    updated = await db["approvals"].find_one({"_id": oid})
    return serialize_approval(updated)


@router.get("/alerts")
async def list_active_alerts(_current_user: ManagerUser) -> list[dict[str, Any]]:
    """Return unacknowledged emergency alerts sorted newest first."""
    db = db_manager.get_database()
    cursor = db["alerts"].find({"acknowledged": False}).sort("created_at", -1)
    return [_serialize_doc(doc) async for doc in cursor]


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Acknowledge an active emergency alert and log an audit event."""
    db = db_manager.get_database()
    oid = parse_object_id(alert_id, "Alert")
    doc = await db["alerts"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")

    now = datetime.now(UTC)
    await db["alerts"].update_one(
        {"_id": oid},
        {
            "$set": {
                "acknowledged": True,
                "acknowledged_by": current_user.id,
                "acknowledged_at": now,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="alert.acknowledged",
        task_id=doc.get("task_id") or alert_id,
        status_before="unacknowledged",
        status_after="acknowledged",
        note=f"Alert acknowledged for room {doc.get('room')}",
    )
    updated = await db["alerts"].find_one({"_id": oid})
    return _serialize_doc(updated)


@router.get("/security")
async def list_security_events(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return prompt-injection security events sorted newest first."""
    db = db_manager.get_database()
    total = await db["security_events"].count_documents({})
    cursor = db["security_events"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc) async for doc in cursor]
    return {"total": total, "skip": skip, "limit": limit, "items": items}


@router.post("/pii/reveal")
async def reveal_pii(
    payload: PIIRevealRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Reveal unmasked email/phone for a single record and write a pii.revealed audit event."""
    db = db_manager.get_database()
    oid = parse_object_id(payload.id, "Record")
    doc = await db[payload.collection].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found")

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="pii.revealed",
        task_id=f"{payload.collection}:{payload.id}",
        status_before="masked",
        status_after="revealed",
        note=f"Manager {current_user.name} revealed PII for {payload.collection}/{payload.id}",
    )
    return _serialize_doc(doc, mask_pii=False)


@router.get("/settings")
async def read_settings(_current_user: ManagerUser) -> dict[str, Any]:
    """Return operational settings including sla_scale."""
    db = db_manager.get_database()
    sla_scale = await get_sla_scale(db)
    return {"sla_scale": sla_scale}


@router.patch("/settings")
async def update_settings(
    payload: SettingsUpdateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Update operational settings (e.g. sla_scale for normal vs fast x10 demo)."""
    db = db_manager.get_database()
    await db["settings"].update_one(
        {"_id": "app_settings"},
        {"$set": {"sla_scale": payload.sla_scale}},
        upsert=True,
    )
    return {"sla_scale": payload.sla_scale}


@router.get("/simulation")
async def list_simulation_staff(_current_user: ManagerUser) -> list[dict[str, Any]]:
    """List staff members and their current simulated behavior."""
    db = db_manager.get_database()
    cursor = db["staff"].find({}, {"name": 1, "department": 1, "role": 1, "sim_behavior": 1}).sort(
        [("department", 1), ("name", 1)]
    )
    return [
        {
            "id": str(doc["_id"]),
            "name": doc["name"],
            "department": doc["department"],
            "role": doc["role"],
            "sim_behavior": doc.get("sim_behavior", "off"),
        }
        async for doc in cursor
    ]


@router.patch("/simulation")
async def update_simulation_behavior(
    payload: SimulationUpdateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Set simulated behavior for a staff member."""
    db = db_manager.get_database()
    oid = parse_object_id(payload.staff_id, "Staff")
    res = await db["staff"].update_one(
        {"_id": oid},
        {"$set": {"sim_behavior": payload.behavior}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")
    return {"staff_id": payload.staff_id, "sim_behavior": payload.behavior}


@router.get("/translations")
async def list_translations(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return translation logs with reviewed and approval rate totals."""
    db = db_manager.get_database()
    total = await db["translations"].count_documents({})
    reviewed = await db["translations"].count_documents({"rating": {"$in": ["up", "down"]}})
    approved = await db["translations"].count_documents({"rating": "up"})
    approved_pct = round((approved / reviewed) * 100, 1) if reviewed > 0 else 0.0

    cursor = db["translations"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc, mask_pii=False) async for doc in cursor]
    return {
        "total": total,
        "reviewed": reviewed,
        "approved_pct": approved_pct,
        "skip": skip,
        "limit": limit,
        "items": items,
    }


@router.post("/translations/{translation_id}/rate")
async def rate_translation(
    translation_id: str,
    payload: TranslationRateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Record manager thumbs up/down feedback on a translation."""
    db = db_manager.get_database()
    oid = parse_object_id(translation_id, "Translation")
    rating = "up" if payload.approved else "down"
    res = await db["translations"].update_one({"_id": oid}, {"$set": {"rating": rating}})
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Translation not found")
    doc = await db["translations"].find_one({"_id": oid})
    return _serialize_doc(doc, mask_pii=False)


@router.get("/analytics")
async def read_analytics(
    _current_user: ManagerUser,
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return manager operational, SLA, recovery, agent, and workload analytics."""
    db = db_manager.get_database()
    return await compute_analytics(db, range_key)


@router.get("/analytics/drilldown")
async def read_analytics_drilldown(
    _current_user: ManagerUser,
    metric: str = Query(..., min_length=1),
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return the exact tasks or events behind an analytics metric."""
    db = db_manager.get_database()
    return await get_metric_drilldown(db, metric=metric, range_key=range_key)


@router.post("/approvals/{approval_id}/reject")
async def reject_request(
    approval_id: str,
    payload: ApprovalRejectRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Reject a pending request with a required reason and notify the guest in chat."""
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Rejection reason is required",
        )

    db = db_manager.get_database()
    oid = parse_object_id(approval_id, "Approval")
    doc = await db["approvals"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")
    if doc["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval already {doc['status']}",
        )

    now = datetime.now(UTC)
    reply_language = await _get_guest_reply_language(db, doc["guest_id"])
    chat_text = format_approval_chat_message(
        approved=False,
        summary=doc["summary"],
        note_or_reason=reason,
        reply_language=reply_language,
    )
    await db["chat_messages"].insert_one(
        {
            "guest_id": doc["guest_id"],
            "role": "assistant",
            "content": chat_text,
            "tasks_created": [],
            "channel": "web",
            "created_at": now,
        }
    )
    await notify_guest_whatsapp_if_linked(db, doc["guest_id"], chat_text)

    await db["approvals"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": "rejected",
                "decision_note": reason,
                "decided_by": current_user.id,
                "decided_at": now,
            }
        },
    )

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="approval.rejected",
        task_id=approval_id,
        status_before="pending",
        status_after="rejected",
        note=reason,
    )

    updated = await db["approvals"].find_one({"_id": oid})
    return serialize_approval(updated)


@router.get("/alerts")
async def list_active_alerts(_current_user: ManagerUser) -> list[dict[str, Any]]:
    """Return unacknowledged emergency alerts sorted newest first."""
    db = db_manager.get_database()
    cursor = db["alerts"].find({"acknowledged": False}).sort("created_at", -1)
    return [_serialize_doc(doc) async for doc in cursor]


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Acknowledge an active emergency alert and log an audit event."""
    db = db_manager.get_database()
    oid = parse_object_id(alert_id, "Alert")
    doc = await db["alerts"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")

    now = datetime.now(UTC)
    await db["alerts"].update_one(
        {"_id": oid},
        {
            "$set": {
                "acknowledged": True,
                "acknowledged_by": current_user.id,
                "acknowledged_at": now,
            }
        },
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="alert.acknowledged",
        task_id=doc.get("task_id") or alert_id,
        status_before="unacknowledged",
        status_after="acknowledged",
        note=f"Alert acknowledged for room {doc.get('room')}",
    )
    updated = await db["alerts"].find_one({"_id": oid})
    return _serialize_doc(updated)


@router.get("/security")
async def list_security_events(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return prompt-injection security events sorted newest first."""
    db = db_manager.get_database()
    total = await db["security_events"].count_documents({})
    cursor = db["security_events"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc) async for doc in cursor]
    return {"total": total, "skip": skip, "limit": limit, "items": items}


@router.post("/pii/reveal")
async def reveal_pii(
    payload: PIIRevealRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Reveal unmasked email/phone for a single record and write a pii.revealed audit event."""
    db = db_manager.get_database()
    oid = parse_object_id(payload.id, "Record")
    doc = await db[payload.collection].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found")

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="pii.revealed",
        task_id=f"{payload.collection}:{payload.id}",
        status_before="masked",
        status_after="revealed",
        note=f"Manager {current_user.name} revealed PII for {payload.collection}/{payload.id}",
    )
    return _serialize_doc(doc, mask_pii=False)


@router.get("/settings")
async def read_settings(_current_user: ManagerUser) -> dict[str, Any]:
    """Return operational settings including sla_scale."""
    db = db_manager.get_database()
    sla_scale = await get_sla_scale(db)
    return {"sla_scale": sla_scale}


@router.patch("/settings")
async def update_settings(
    payload: SettingsUpdateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Update operational settings (e.g. sla_scale for normal vs fast x10 demo)."""
    db = db_manager.get_database()
    await db["settings"].update_one(
        {"_id": "app_settings"},
        {"$set": {"sla_scale": payload.sla_scale}},
        upsert=True,
    )
    return {"sla_scale": payload.sla_scale}


@router.get("/simulation")
async def list_simulation_staff(_current_user: ManagerUser) -> list[dict[str, Any]]:
    """List staff members and their current simulated behavior."""
    db = db_manager.get_database()
    cursor = db["staff"].find({}, {"name": 1, "department": 1, "role": 1, "sim_behavior": 1}).sort(
        [("department", 1), ("name", 1)]
    )
    return [
        {
            "id": str(doc["_id"]),
            "name": doc["name"],
            "department": doc["department"],
            "role": doc["role"],
            "sim_behavior": doc.get("sim_behavior", "off"),
        }
        async for doc in cursor
    ]


@router.patch("/simulation")
async def update_simulation_behavior(
    payload: SimulationUpdateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Set simulated behavior for a staff member."""
    db = db_manager.get_database()
    oid = parse_object_id(payload.staff_id, "Staff")
    res = await db["staff"].update_one(
        {"_id": oid},
        {"$set": {"sim_behavior": payload.behavior}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")
    return {"staff_id": payload.staff_id, "sim_behavior": payload.behavior}


@router.get("/translations")
async def list_translations(
    _current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return translation logs with reviewed and approval rate totals."""
    db = db_manager.get_database()
    total = await db["translations"].count_documents({})
    reviewed = await db["translations"].count_documents({"rating": {"$in": ["up", "down"]}})
    approved = await db["translations"].count_documents({"rating": "up"})
    approved_pct = round((approved / reviewed) * 100, 1) if reviewed > 0 else 0.0

    cursor = db["translations"].find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = [_serialize_doc(doc, mask_pii=False) async for doc in cursor]
    return {
        "total": total,
        "reviewed": reviewed,
        "approved_pct": approved_pct,
        "skip": skip,
        "limit": limit,
        "items": items,
    }


@router.post("/translations/{translation_id}/rate")
async def rate_translation(
    translation_id: str,
    payload: TranslationRateRequest,
    _current_user: ManagerUser,
) -> dict[str, Any]:
    """Record manager thumbs up/down feedback on a translation."""
    db = db_manager.get_database()
    oid = parse_object_id(translation_id, "Translation")
    rating = "up" if payload.approved else "down"
    res = await db["translations"].update_one({"_id": oid}, {"$set": {"rating": rating}})
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Translation not found")
    doc = await db["translations"].find_one({"_id": oid})
    return _serialize_doc(doc, mask_pii=False)


@router.get("/analytics")
async def read_analytics(
    _current_user: ManagerUser,
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return manager operational, SLA, recovery, agent, and workload analytics."""
    db = db_manager.get_database()
    return await compute_analytics(db, range_key)


@router.get("/analytics/drilldown")
async def read_analytics_drilldown(
    _current_user: ManagerUser,
    metric: str = Query(..., min_length=1),
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return the exact tasks or events behind an analytics metric."""
    db = db_manager.get_database()
    return await get_metric_drilldown(db, metric=metric, range_key=range_key)
