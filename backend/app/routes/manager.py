"""Manager-only sandbox reset and read-only data browser endpoints."""

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.analytics import compute_analytics, get_metric_drilldown
from app.config import get_settings
from app.dependencies import (
    ACTIVE_STAY_STATUSES,
    compute_stay_expiry,
    ensure_not_support_view,
    get_user_tenant_db,
    require_role,
)
from app.email_service import build_accept_invite_url, queue_invite_email
from app.eval_runner import start_eval_run
from app.platform import compute_user_invite_status, update_hotel_location_for_manager
from app.policy import format_approval_chat_message, serialize_approval
from app.safety import mask_email, mask_phone, redact_pii
from app.sandbox import HOTEL_NAME, SANDBOX_COLLECTIONS, reset_sandbox_data
from app.schemas import (
    ApprovalApproveRequest,
    ApprovalRejectRequest,
    DepartmentCapacitiesRequest,
    EvalRunRequest,
    HotelLocationUpdateRequest,
    PIIRevealRequest,
    SettingsUpdateRequest,
    SimulationUpdateRequest,
    StaffCreateRequest,
    StaffUpdateRequest,
    TranslationRateRequest,
    UserOut,
    VoiceSettingsUpdateRequest,
)
from app.security import create_stay_qr_token, generate_invite_token
from app.staff_service import (
    DEFAULT_CAPACITY,
    compute_staff_availability,
    current_shift_name,
    get_active_task_counts,
    get_department_capacities,
    is_staff_scheduled_now,
    reassign_tasks_for_deactivated_staff,
)
from app.task_service import (
    create_task_record,
    get_sla_scale,
    parse_object_id,
    record_audit_event,
    serialize_audit,
)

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
        elif mask_pii and key == "phone" and isinstance(value, str):
            serialized[key] = mask_phone(value)
        elif mask_pii and key in {"note", "message", "reply"} and isinstance(value, str):
            serialized[key] = redact_pii(value)
        else:
            serialized[key] = value
    return serialized


@router.post("/sandbox/reset")
async def reset_sandbox(current_user: ManagerUser) -> dict[str, Any]:
    """Wipe and deterministically recreate sample data (sandbox/demo hotel only)."""
    ensure_not_support_view(current_user)
    if current_user.hotel_slug != "al-noor-grand-dubai":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sample data seeding is only available for the sandbox/demo hotel",
        )
    db = get_user_tenant_db(current_user)
    result = await reset_sandbox_data(db, hotel_name=current_user.hotel_name or HOTEL_NAME)
    return {"status": "ok", **result}


@router.get("/data/summary")
async def get_data_summary(current_user: ManagerUser) -> dict[str, Any]:
    """Return document counts for each sandbox collection and the last reset time."""
    db = get_user_tenant_db(current_user)
    counts: dict[str, int] = {}
    for name in SANDBOX_COLLECTIONS:
        counts[name] = await db[name].count_documents({})

    meta = await db["sandbox_meta"].find_one({"key": "sandbox"})
    return {
        "hotel_name": current_user.hotel_name or HOTEL_NAME,
        "last_reset": meta.get("last_reset") if meta else None,
        "counts": counts,
    }


@router.get("/data/{collection}")
async def list_collection_data(
    collection: str,
    current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return a paged slice of documents from an allowed sandbox collection."""
    if collection not in SANDBOX_COLLECTIONS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown collection '{collection}'",
        )

    db = get_user_tenant_db(current_user)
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


def _build_audit_query(
    *,
    task_id: str | None,
    actor_type: str | None,
    action: str | None,
    start_date: str | None,
    end_date: str | None,
) -> dict[str, Any]:
    """Build a MongoDB filter dict for audit_events."""
    query: dict[str, Any] = {}
    if task_id and task_id.strip():
        query["task_id"] = task_id.strip()
    if actor_type and actor_type.strip():
        query["actor.type"] = actor_type.strip()
    if action and action.strip():
        query["action"] = action.strip()

    ts_filter: dict[str, datetime] = {}
    if start_date and start_date.strip():
        try:
            dt = datetime.fromisoformat(start_date.strip())
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            ts_filter["$gte"] = dt
        except ValueError:
            pass
    if end_date and end_date.strip():
        try:
            dt = datetime.fromisoformat(end_date.strip())
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            if len(end_date.strip()) == 10:
                dt = dt + timedelta(days=1)
            ts_filter["$lt"] = dt
        except ValueError:
            pass
    if ts_filter:
        query["timestamp"] = ts_filter
    return query


@router.get("/audit")
async def list_audit_events(
    current_user: ManagerUser,
    task_id: str | None = Query(None),
    actor_type: str | None = Query(None),
    action: str | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=200),
) -> dict[str, Any]:
    """Return append-only audit events with filters, ordering, and paging."""
    db = get_user_tenant_db(current_user)
    query = _build_audit_query(
        task_id=task_id,
        actor_type=actor_type,
        action=action,
        start_date=start_date,
        end_date=end_date,
    )
    sort_dir = 1 if order == "asc" else -1
    total = await db["audit_events"].count_documents(query)
    cursor = db["audit_events"].find(query).sort("timestamp", sort_dir).skip(skip).limit(limit)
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


@router.get("/audit/export")
async def export_audit_csv(
    current_user: ManagerUser,
    task_id: str | None = Query(None),
    actor_type: str | None = Query(None),
    action: str | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
) -> Response:
    """Export filtered audit events as CSV (with masked PII) and record an audit.exported event."""
    db = get_user_tenant_db(current_user)
    query = _build_audit_query(
        task_id=task_id,
        actor_type=actor_type,
        action=action,
        start_date=start_date,
        end_date=end_date,
    )
    cursor = db["audit_events"].find(query).sort("timestamp", 1)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "timestamp",
            "task_id",
            "action",
            "actor_id",
            "actor_role",
            "actor_type",
            "status_before",
            "status_after",
            "note",
        ]
    )
    async for doc in cursor:
        ev = serialize_audit(doc)
        actor = ev.get("actor", {})
        writer.writerow(
            [
                ev["timestamp"],
                ev["task_id"],
                ev["action"],
                actor.get("id", ""),
                actor.get("role", ""),
                actor.get("type", ""),
                ev.get("status_before") or "",
                ev["status_after"],
                redact_pii(ev.get("note") or ""),
            ]
        )

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="audit.exported",
        task_id=task_id.strip() if task_id and task_id.strip() else "all",
        status_before=None,
        status_after="exported",
        note=f"CSV export (actor_type={actor_type or 'all'}, action={action or 'all'})",
    )

    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="tamam-audit.csv"'},
    )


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
    current_user: ManagerUser,
    approval_status: str | None = Query(None, alias="status"),
) -> dict[str, Any]:
    """List approval requests (optionally filtered by status) plus pending count."""
    db = get_user_tenant_db(current_user)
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
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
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
    details = doc.get("details") if isinstance(doc.get("details"), dict) else {}
    kind = details.get("kind")

    if kind == "extension" and details.get("extension_id"):
        from app.db import db_manager
        from app.platform import get_hotel_by_id
        from app.stay_modification_service import approve_extension_request

        hotel_doc = (
            await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
        )
        await approve_extension_request(
            db,
            hotel_doc,
            str(details["extension_id"]),
            actor_id=current_user.id,
            actor_role=current_user.role,
            note=note,
        )
        await db["approvals"].update_one(
            {"_id": oid},
            {
                "$set": {
                    "status": "approved",
                    "decision_note": note,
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
            action="approval.approved",
            task_id=approval_id,
            status_before="pending",
            status_after="approved",
            note=note,
        )
        updated = await db["approvals"].find_one({"_id": oid})
        return serialize_approval(updated)

    if kind == "early_departure_refund" and details.get("booking_id"):
        from app.payment_service import refund_booking_amount

        b_doc = await db["bookings"].find_one(
            {"_id": parse_object_id(str(details["booking_id"]), "Booking")}
        )
        if b_doc:
            await refund_booking_amount(
                db,
                b_doc,
                amount=float(details.get("refund_amount") or 0.0),
                reason=note or "Early departure unused nights refund approved by manager",
                actor_id=current_user.id,
                actor_role=current_user.role,
            )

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


@router.post("/approvals/{approval_id}/reject")
async def reject_request(
    approval_id: str,
    current_user: ManagerUser,
    payload: ApprovalRejectRequest,
) -> dict[str, Any]:
    """Reject/decline a pending approval request and notify the guest."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(approval_id, "Approval")
    doc = await db["approvals"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")
    if doc["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"Approval already {doc['status']}"
        )

    reason = payload.reason.strip()
    now = datetime.now(UTC)
    details = doc.get("details") if isinstance(doc.get("details"), dict) else {}
    if details.get("kind") == "extension" and details.get("extension_id"):
        from app.stay_modification_service import decline_extension_request

        await decline_extension_request(
            db, str(details["extension_id"]), actor_id=current_user.id, reason=reason
        )
    else:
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
async def list_active_alerts(current_user: ManagerUser) -> list[dict[str, Any]]:
    """Return unacknowledged emergency alerts sorted newest first."""
    db = get_user_tenant_db(current_user)
    cursor = db["alerts"].find({"acknowledged": False}).sort("created_at", -1)
    return [_serialize_doc(doc) async for doc in cursor]


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Acknowledge an active emergency alert and log an audit event."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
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
    current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return prompt-injection security events sorted newest first."""
    db = get_user_tenant_db(current_user)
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
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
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
async def read_settings(current_user: ManagerUser) -> dict[str, Any]:
    """Return operational settings including sla_scale."""
    db = get_user_tenant_db(current_user)
    sla_scale = await get_sla_scale(db)
    return {"sla_scale": sla_scale}


@router.patch("/settings")
async def update_settings(
    payload: SettingsUpdateRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Update operational settings (e.g. sla_scale for normal vs fast x10 demo)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    await db["settings"].update_one(
        {"key": "app_settings"},
        {"$set": {"sla_scale": payload.sla_scale}},
        upsert=True,
    )
    return {"sla_scale": payload.sla_scale}


@router.get("/simulation")
async def list_simulation_staff(current_user: ManagerUser) -> list[dict[str, Any]]:
    """List staff members and their current simulated behavior."""
    db = get_user_tenant_db(current_user)
    cursor = (
        db["staff"]
        .find({}, {"name": 1, "department": 1, "role": 1, "sim_behavior": 1})
        .sort([("department", 1), ("name", 1)])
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
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Set simulated behavior for a staff member."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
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
    current_user: ManagerUser,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Return translation logs with reviewed and approval rate totals."""
    db = get_user_tenant_db(current_user)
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
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Record manager thumbs up/down feedback on a translation."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(translation_id, "Translation")
    rating = "up" if payload.approved else "down"
    res = await db["translations"].update_one({"_id": oid}, {"$set": {"rating": rating}})
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Translation not found")
    doc = await db["translations"].find_one({"_id": oid})
    return _serialize_doc(doc, mask_pii=False)


@router.get("/analytics")
async def read_analytics(
    current_user: ManagerUser,
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return manager operational, SLA, recovery, agent, and workload analytics."""
    from app.checkout_feedback_service import get_feedback_kpi_summary
    from app.db import db_manager
    from app.platform import get_hotel_by_id
    from app.table_booking_service import get_covers_today_kpi

    db = get_user_tenant_db(current_user)
    data = await compute_analytics(db, range_key, current_user.hotel_timezone)
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "")
    data["covers_today"] = await get_covers_today_kpi(db, hotel_doc)
    data["feedback_kpis"] = await get_feedback_kpi_summary(db)
    return data


@router.get("/analytics/drilldown")
async def read_analytics_drilldown(
    current_user: ManagerUser,
    metric: str = Query(..., min_length=1),
    range_key: str = Query("24h", alias="range", pattern="^(today|24h|7d|all)$"),
) -> dict[str, Any]:
    """Return the exact tasks or events behind an analytics metric."""
    db = get_user_tenant_db(current_user)
    return await get_metric_drilldown(
        db, metric=metric, range_key=range_key, zone=current_user.hotel_timezone
    )


@router.get("/agent-runs")
async def list_manager_agent_runs(
    current_user: ManagerUser,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    """Return paginated guest agent runs with error_type for manager inspection."""
    db = get_user_tenant_db(current_user)
    total = await db["agent_runs"].count_documents({})
    docs = (
        await db["agent_runs"]
        .find({})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(length=limit)
    )
    items = []
    for doc in docs:
        items.append(
            {
                "id": str(doc["_id"]),
                "guest_first_name": doc.get("guest_first_name", "Guest"),
                "room": doc.get("room", ""),
                "message": doc.get("message", ""),
                "model": doc.get("model", ""),
                "tool_calls": doc.get("tool_calls", []),
                "tasks_created": doc.get("tasks_created", []),
                "reply": doc.get("reply", ""),
                "latency_ms": doc.get("latency_ms", 0),
                "error": doc.get("error"),
                "error_type": doc.get("error_type"),
                "fallback_used": bool(doc.get("fallback_used", False)),
                "created_at": doc["created_at"].isoformat()
                if isinstance(doc.get("created_at"), datetime)
                else str(doc.get("created_at") or ""),
            }
        )
    return {"total": total, "skip": skip, "limit": limit, "items": items}


@router.get("/eval/config")
async def read_eval_config(current_user: ManagerUser) -> dict[str, Any]:
    """Return whether EVAL_ENABLED is active."""
    return {"eval_enabled": get_settings().eval_enabled}


@router.post("/eval/run")
async def trigger_eval_run(
    payload: EvalRunRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Start an evaluation suite run in the background (only when EVAL_ENABLED=true)."""
    if not get_settings().eval_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Evaluation runner is disabled (EVAL_ENABLED=false)",
        )
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    return await start_eval_run(db, categories=payload.categories, repeats=payload.repeats)


@router.get("/eval/runs")
async def list_eval_runs(current_user: ManagerUser) -> list[dict[str, Any]]:
    """List past and active evaluation runs (excluding full result arrays)."""
    db = get_user_tenant_db(current_user)
    cursor = db["eval_runs"].find({}, {"results": 0}).sort("started_at", -1).limit(50)
    return [_serialize_doc(doc, mask_pii=False) async for doc in cursor]


@router.get("/eval/runs/{run_id}")
async def get_eval_run(run_id: str, current_user: ManagerUser) -> dict[str, Any]:
    """Return full details, aggregates, and per-scenario results for one eval run."""
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(run_id, "EvalRun")
    doc = await db["eval_runs"].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eval run not found")
    return _serialize_doc(doc, mask_pii=False)


@router.get("/stay-access")
async def list_stay_access(current_user: ManagerUser) -> list[dict[str, Any]]:
    """List reservations with booking codes and signed QR tokens for stay access."""
    db = get_user_tenant_db(current_user)
    cursor = (
        db["reservations"]
        .find({"status": {"$in": list(ACTIVE_STAY_STATUSES)}})
        .sort([("is_demo", -1), ("room_number", 1)])
        .limit(200)
    )
    items: list[dict[str, Any]] = []
    profile = await db["settings"].find_one({"key": "hotel_profile"}) or {}
    async for doc in cursor:
        res_id = str(doc["_id"])
        stay_nonce = str(doc.get("stay_nonce") or res_id)
        stay_token = create_stay_qr_token(res_id, stay_nonce)
        expires_at = compute_stay_expiry(
            doc["check_out"],
            current_user.hotel_timezone,
            (profile.get("check_out_time") or "12:00")
            if doc.get("source") == "public_booking"
            else None,
        )
        items.append(
            {
                "id": res_id,
                "booking_code": doc.get("booking_code") or f"TM-{res_id[-4:].upper()}",
                "guest_name": doc.get("guest_name", ""),
                "room_number": doc.get("room_number", ""),
                "status": doc.get("status", ""),
                "check_in": doc["check_in"].isoformat(),
                "check_out": doc["check_out"].isoformat(),
                "expires_at": expires_at.isoformat(),
                "stay_token": stay_token,
                "is_demo": bool(doc.get("is_demo", False)),
            }
        )
    return items


@router.get("/team")
async def list_team(current_user: ManagerUser) -> dict[str, Any]:
    """List all staff members with live availability, capacity, and shifts."""
    db = get_user_tenant_db(current_user)
    now = datetime.now(UTC)
    today_iso = now.date().isoformat()
    shift_name = current_shift_name(now)

    capacities = await get_department_capacities(db)
    counts = await get_active_task_counts(db)

    one_off_by_email: dict[str, list[dict[str, str]]] = {}
    current_shift_emails: set[str] = set()
    async for s in db["shifts"].find({"date": {"$gte": today_iso}}).sort("date", 1):
        email = s.get("staff_email", "")
        one_off_by_email.setdefault(email, []).append({"date": s["date"], "shift": s["shift"]})
        if s["date"] == today_iso and s["shift"] == shift_name:
            current_shift_emails.add(email)

    users_by_email: dict[str, dict[str, Any]] = {}
    async for u in db["users"].find({"role": "staff"}):
        users_by_email[u["email"]] = u

    staff_list: list[dict[str, Any]] = []
    async for doc in db["staff"].find({}).sort([("_id", -1)]):
        sid = str(doc["_id"])
        dept = doc["department"]
        email = doc["email"]
        user_doc = users_by_email.get(email)
        cap = capacities.get(dept, DEFAULT_CAPACITY)
        active_tasks = counts.get(sid, 0)
        scheduled = is_staff_scheduled_now(doc, current_shift_emails, now)
        availability = compute_staff_availability(
            doc,
            active_tasks=active_tasks,
            capacity=cap,
            on_shift_scheduled=scheduled,
        )
        staff_list.append(
            {
                "id": sid,
                "user_id": doc.get("user_id") or (str(user_doc["_id"]) if user_doc else None),
                "name": doc["name"],
                "email": email,
                "phone": doc.get("phone"),
                "department": dept,
                "languages": doc.get("languages", ["en"]),
                "role": doc.get("role", "staff"),
                "active": doc.get("active", True) is not False,
                "shift_toggle": doc.get("shift_toggle"),
                "on_shift_scheduled": scheduled,
                "active_tasks": active_tasks,
                "capacity": cap,
                "availability": availability,
                "weekly_shifts": doc.get("weekly_shifts") or {},
                "one_off_shifts": one_off_by_email.get(email, []),
                "status": compute_user_invite_status(user_doc)
                if user_doc
                else ("active" if doc.get("active", True) else "deactivated"),
                "invite_sent_at": (
                    user_doc["invite_sent_at"].isoformat()
                    if user_doc and isinstance(user_doc.get("invite_sent_at"), datetime)
                    else None
                ),
                "email_status": user_doc.get("email_status") if user_doc else None,
                "email_error": user_doc.get("email_error") if user_doc else None,
            }
        )

    return {"staff": staff_list, "department_capacities": capacities}


@router.post("/team", status_code=status.HTTP_201_CREATED)
async def create_team_member(
    payload: StaffCreateRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Create a staff member account and profile with temp password or invite link."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    email = payload.email.strip().lower()
    if await db["users"].find_one({"email": email}) or await db["staff"].find_one({"email": email}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A team member with this email already exists",
        )

    now = datetime.now(UTC)
    raw_token, token_hash = generate_invite_token()
    invite_expires_at = now + timedelta(hours=48)

    user_res = await db["users"].insert_one(
        {
            "name": payload.name.strip(),
            "email": email,
            "password_hash": None,
            "role": "staff",
            "department": payload.department,
            "status": "invited",
            "active": False,
            "must_change_password": False,
            "invite_token_hash": token_hash,
            "invite_purpose": "invite",
            "invite_expires_at": invite_expires_at,
            "invite_sent_at": now,
            "email_status": "queued",
            "email_error": None,
            "created_at": now,
        }
    )
    user_id = str(user_res.inserted_id)

    staff_res = await db["staff"].insert_one(
        {
            "name": payload.name.strip(),
            "email": email,
            "phone": payload.phone.strip() if payload.phone else None,
            "department": payload.department,
            "role": payload.role,
            "languages": payload.languages,
            "user_id": user_id,
            "active": False,
            "shift_toggle": None,
            "weekly_shifts": {},
            "sim_behavior": "off",
            "created_at": now,
        }
    )
    staff_id = str(staff_res.inserted_id)

    email_status = queue_invite_email(
        user_id=user_id,
        hotel_id=db.hotel_id,
        hotel_name=current_user.hotel_name or "Tamam",
        hotel_slug=None,
        role=payload.role,
        to_email=email,
        recipient_name=payload.name.strip(),
        token=raw_token,
        expires_hours=48,
        purpose="invite",
    )
    if email_status == "not_configured":
        await db["users"].update_one(
            {"_id": user_res.inserted_id}, {"$set": {"email_status": "not_configured"}}
        )

    masked = mask_email(email)
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="invite.created",
        task_id=staff_id,
        status_before=None,
        status_after="invited",
        note=f"Invited {payload.role} {payload.name.strip()} ({masked}) in {payload.department}",
    )

    return {
        "id": staff_id,
        "user_id": user_id,
        "name": payload.name.strip(),
        "email": email,
        "masked_email": masked,
        "department": payload.department,
        "role": payload.role,
        "status": "invited",
        "invite_url": build_accept_invite_url(raw_token),
        "invite_sent_at": now.isoformat(),
        "email_status": email_status,
    }


@router.patch("/team/capacities")
async def update_department_capacities(
    payload: DepartmentCapacitiesRequest,
    current_user: ManagerUser,
) -> dict[str, int]:
    """Update active task capacity per person for each department."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    cleaned = {dept: max(1, min(20, int(cap))) for dept, cap in payload.capacities.items()}
    await db["settings"].update_one(
        {"key": "department_capacities"},
        {"$set": {"capacities": cleaned}},
        upsert=True,
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="team.capacity_updated",
        task_id="department_capacities",
        status_before=None,
        status_after="updated",
        note=f"Updated department capacities: {cleaned}",
    )
    return await get_department_capacities(db)


@router.patch("/team/{staff_id}")
async def update_team_member(
    staff_id: str,
    payload: StaffUpdateRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Edit a staff member's profile, languages, role, or shifts (weekly + one-off)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(staff_id, "Staff")
    staff_doc = await db["staff"].find_one({"_id": oid})
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")

    updates: dict[str, Any] = {}
    user_updates: dict[str, Any] = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip()
        user_updates["name"] = payload.name.strip()
    if payload.phone is not None:
        updates["phone"] = payload.phone.strip() or None
    if payload.department is not None:
        updates["department"] = payload.department
        user_updates["department"] = payload.department
    if payload.languages is not None:
        updates["languages"] = payload.languages
    if payload.role is not None:
        updates["role"] = payload.role
    if payload.weekly_shifts is not None:
        updates["weekly_shifts"] = payload.weekly_shifts

    if updates:
        await db["staff"].update_one({"_id": oid}, {"$set": updates})
    if user_updates:
        await db["users"].update_one({"email": staff_doc["email"]}, {"$set": user_updates})

    dept_for_shift = updates.get("department", staff_doc["department"])
    name_for_shift = updates.get("name", staff_doc["name"])

    if payload.add_one_off_shift:
        s_date = str(payload.add_one_off_shift.get("date", "")).strip()
        s_shift = str(payload.add_one_off_shift.get("shift", "")).strip()
        if s_date and s_shift in {"morning", "evening", "night"}:
            await db["shifts"].update_one(
                {
                    "date": s_date,
                    "shift": s_shift,
                    "staff_email": staff_doc["email"],
                },
                {
                    "$set": {
                        "date": s_date,
                        "shift": s_shift,
                        "department": dept_for_shift,
                        "staff_name": name_for_shift,
                        "staff_email": staff_doc["email"],
                    }
                },
                upsert=True,
            )

    if payload.remove_one_off_shift:
        s_date = str(payload.remove_one_off_shift.get("date", "")).strip()
        s_shift = str(payload.remove_one_off_shift.get("shift", "")).strip()
        if s_date and s_shift:
            await db["shifts"].delete_one(
                {
                    "date": s_date,
                    "shift": s_shift,
                    "staff_email": staff_doc["email"],
                }
            )

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="team.staff_updated",
        task_id=staff_id,
        status_before=None,
        status_after="updated",
        note=f"Updated {name_for_shift} ({', '.join(updates.keys()) or 'shifts'})",
    )
    return {"ok": True, "id": staff_id}


@router.post("/team/{staff_id}/deactivate")
async def deactivate_team_member(
    staff_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Deactivate a staff member, block login, and reassign their open tasks."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(staff_id, "Staff")
    staff_doc = await db["staff"].find_one({"_id": oid})
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")

    await db["staff"].update_one(
        {"_id": oid},
        {"$set": {"active": False, "shift_toggle": "ended"}},
    )
    await db["users"].update_one(
        {"email": staff_doc["email"]},
        {"$set": {"active": False, "status": "deactivated"}},
    )

    reassigned_count = await reassign_tasks_for_deactivated_staff(
        db,
        staff_doc,
        actor_id=current_user.id,
        actor_role=current_user.role,
    )

    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="team.staff_deactivated",
        task_id=staff_id,
        status_before="active",
        status_after="deactivated",
        note=f"Deactivated {staff_doc['name']}; reassigned {reassigned_count} open task(s)",
    )
    return {"ok": True, "reassigned_tasks": reassigned_count}


@router.post("/team/{staff_id}/reactivate")
async def reactivate_team_member(
    staff_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Reactivate a deactivated staff member."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(staff_id, "Staff")
    staff_doc = await db["staff"].find_one({"_id": oid})
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")

    await db["staff"].update_one(
        {"_id": oid},
        {"$set": {"active": True, "shift_toggle": None}},
    )
    await db["users"].update_one(
        {"email": staff_doc["email"]},
        {"$set": {"active": True, "status": "active"}},
    )
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="team.staff_reactivated",
        task_id=staff_id,
        status_before="deactivated",
        status_after="active",
        note=f"Reactivated {staff_doc['name']}",
    )
    return {"ok": True}


@router.post("/team/{staff_id}/resend-invite")
async def resend_team_member_invite(
    staff_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Generate a fresh 48h invite token (invalidating the old one) and resend email."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(staff_id, "Staff")
    staff_doc = await db["staff"].find_one({"_id": oid})
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")

    user_doc = await db["users"].find_one({"email": staff_doc["email"]})
    if user_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User account not found")

    now = datetime.now(UTC)
    last_sent = user_doc.get("invite_sent_at")
    if isinstance(last_sent, datetime):
        last_utc = last_sent if last_sent.tzinfo else last_sent.replace(tzinfo=UTC)
        if (now - last_utc).total_seconds() < 30:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Please wait 30 seconds before resending an invite",
            )

    raw_token, token_hash = generate_invite_token()
    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "status": "invited",
                "active": False,
                "invite_token_hash": token_hash,
                "invite_purpose": "invite",
                "invite_expires_at": now + timedelta(hours=48),
                "invite_sent_at": now,
                "email_status": "queued",
                "email_error": None,
            }
        },
    )
    email_status = queue_invite_email(
        user_id=str(user_doc["_id"]),
        hotel_id=db.hotel_id,
        hotel_name=current_user.hotel_name or "Tamam",
        hotel_slug=None,
        role=staff_doc.get("role", "staff"),
        to_email=staff_doc["email"],
        recipient_name=staff_doc["name"],
        token=raw_token,
        expires_hours=48,
        purpose="invite",
    )
    if email_status == "not_configured":
        await db["users"].update_one(
            {"_id": user_doc["_id"]}, {"$set": {"email_status": "not_configured"}}
        )

    masked = mask_email(staff_doc["email"])
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="invite.resent",
        task_id=staff_id,
        status_before=None,
        status_after="invited",
        note=f"Resent invite to {staff_doc['name']} ({masked})",
    )
    return {
        "invite_url": build_accept_invite_url(raw_token),
        "email_status": email_status,
        "masked_email": masked,
        "invite_sent_at": now.isoformat(),
    }


@router.post("/team/{staff_id}/reset-password")
async def reset_team_member_password(
    staff_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Issue a single-use 1h password reset link for a staff member and email it."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(staff_id, "Staff")
    staff_doc = await db["staff"].find_one({"_id": oid})
    if staff_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")

    user_doc = await db["users"].find_one({"email": staff_doc["email"]})
    if user_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User account not found")

    now = datetime.now(UTC)
    raw_token, token_hash = generate_invite_token()
    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "invite_token_hash": token_hash,
                "invite_purpose": "reset",
                "invite_expires_at": now + timedelta(hours=1),
                "invite_sent_at": now,
                "email_status": "queued",
                "email_error": None,
            }
        },
    )
    email_status = queue_invite_email(
        user_id=str(user_doc["_id"]),
        hotel_id=db.hotel_id,
        hotel_name=current_user.hotel_name or "Tamam",
        hotel_slug=None,
        role=staff_doc.get("role", "staff"),
        to_email=staff_doc["email"],
        recipient_name=staff_doc["name"],
        token=raw_token,
        expires_hours=1,
        purpose="reset",
    )
    if email_status == "not_configured":
        await db["users"].update_one(
            {"_id": user_doc["_id"]}, {"$set": {"email_status": "not_configured"}}
        )

    masked = mask_email(staff_doc["email"])
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="password.reset",
        task_id=staff_id,
        status_before=None,
        status_after="reset_sent",
        note=f"Issued password reset link for {staff_doc['name']} ({masked})",
    )
    return {
        "invite_url": build_accept_invite_url(raw_token),
        "email_status": email_status,
        "masked_email": masked,
    }


@router.get("/eval/runs/{run_id}/progress")
async def get_eval_run_progress(run_id: str, current_user: ManagerUser) -> dict[str, Any]:
    """Return lightweight progress and status for an eval run."""
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(run_id, "EvalRun")
    doc = await db["eval_runs"].find_one(
        {"_id": oid},
        {"status": 1, "progress": 1, "error": 1, "started_at": 1, "finished_at": 1},
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eval run not found")
    return _serialize_doc(doc, mask_pii=False)


@router.patch("/hotel-location")
async def sync_hotel_location(
    payload: HotelLocationUpdateRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Sync detected timezone and location (city/country) for the manager's hotel."""
    ensure_not_support_view(current_user)
    if not current_user.hotel_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotel not found")
    updated = await update_hotel_location_for_manager(
        current_user.hotel_id,
        payload.model_dump(exclude_none=True),
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotel not found")
    return {"hotel": updated}


@router.post("/reservations/{reservation_id}/checkout")
async def checkout_reservation(reservation_id: str, current_user: ManagerUser) -> dict[str, Any]:
    """Check out a guest reservation and mark the room dirty (audited)."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(reservation_id, "Reservation")
    res_doc = await db["reservations"].find_one({"_id": oid})
    if res_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    from app.checkout_feedback_service import perform_checkout
    from app.db import db_manager
    from app.platform import get_hotel_by_id

    prev_status = res_doc.get("status")
    hotel = await get_hotel_by_id(db_manager.get_database(), db.hotel_id)
    result = await perform_checkout(
        db, hotel or {}, res_doc, source="manager", actor_id=current_user.id, actor_role="manager"
    )
    if result.get("already_checked_out"):
        return {"ok": True, "reservation_id": reservation_id, "status": "checked_out"}
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role="manager",
        action="stay.checked_out",
        task_id=reservation_id,
        status_before=prev_status,
        status_after="checked_out",
        note=f"Checked out room {res_doc.get('room_number', '—')}",
    )
    return {"ok": True, "reservation_id": reservation_id, "status": "checked_out"}


@router.get("/voice/calls")
async def list_manager_voice_calls(current_user: ManagerUser) -> dict[str, Any]:
    """Return voice call history, transcripts, and monthly minutes usage vs cap."""
    from app.voice_service import get_monthly_voice_minutes, get_voice_settings

    db = get_user_tenant_db(current_user)
    settings = await get_voice_settings(db)
    used_minutes = await get_monthly_voice_minutes(db)
    docs = await db["voice_calls"].find({}).sort("started_at", -1).to_list(length=200)
    calls = []
    for d in docs:
        calls.append(
            {
                "id": str(d["_id"]),
                "call_id": d.get("call_id", ""),
                "caller_masked": d.get("caller_masked", ""),
                "verified": bool(d.get("verified", False)),
                "verification_method": d.get("verification_method"),
                "room_number": d.get("room_number"),
                "language": d.get("language", "en"),
                "status": d.get("status", "active"),
                "duration_seconds": int(d.get("duration_seconds") or 0),
                "turns": int(d.get("turns") or 0),
                "outcome": d.get("outcome", "active"),
                "termination_reason": d.get("termination_reason", ""),
                "tasks_created": d.get("tasks_created", []),
                "errors": d.get("errors", []),
                "bolna_credits": float(d.get("bolna_credits") or d.get("cost_estimate") or 0.0),
                "time_to_first_audio_ms": d.get("time_to_first_audio_ms"),
                "summary": d.get("summary"),
                "transcript": d.get("transcript", []),
                "started_at": d["started_at"].isoformat()
                if isinstance(d.get("started_at"), datetime)
                else None,
                "ended_at": d["ended_at"].isoformat()
                if isinstance(d.get("ended_at"), datetime)
                else None,
            }
        )
    from app.callback_service import serialize_callback_request

    cb_docs = await db["callback_requests"].find({}).sort("created_at", -1).to_list(length=200)
    dnc_docs = await db["do_not_call"].find({}).sort("created_at", -1).to_list(length=200)
    return {
        "minutes_used": used_minutes,
        "monthly_minutes_cap": settings["monthly_minutes_cap"],
        "calls": calls,
        "callbacks": [serialize_callback_request(c) for c in cb_docs],
        "do_not_call": [
            {
                "id": str(x["_id"]),
                "phone_masked": x.get("phone_masked", ""),
                "reason": x.get("reason", ""),
                "created_at": x["created_at"].isoformat()
                if isinstance(x.get("created_at"), datetime)
                else None,
            }
            for x in dnc_docs
        ],
    }


@router.get("/voice/settings")
async def read_manager_voice_settings(
    request: Request,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Return per-hotel voice settings."""
    from app.voice_service import get_voice_settings

    vs = await get_voice_settings(get_user_tenant_db(current_user))
    base_url = str(request.base_url).rstrip("/")
    tok = vs["voice_token"]
    vs["turn_url"] = f"{base_url}/voice/turn/{tok}"
    vs["events_url"] = f"{base_url}/voice/events/{tok}"
    return vs


@router.put("/voice/settings")
async def save_manager_voice_settings(
    request: Request,
    payload: VoiceSettingsUpdateRequest,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Update per-hotel voice settings."""
    from app.voice_service import update_voice_settings

    ensure_not_support_view(current_user)
    vs = await update_voice_settings(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )
    base_url = str(request.base_url).rstrip("/")
    tok = vs["voice_token"]
    vs["turn_url"] = f"{base_url}/voice/turn/{tok}"
    vs["events_url"] = f"{base_url}/voice/events/{tok}"
    return vs


@router.post("/voice/settings/regenerate-token")
async def regenerate_manager_voice_token(current_user: ManagerUser) -> dict[str, Any]:
    """Regenerate the per-hotel voice webhook token."""
    from app.bolna_client import get_account
    from app.voice_service import regenerate_voice_token

    ensure_not_support_view(current_user)
    vs = await regenerate_voice_token(get_user_tenant_db(current_user), actor_id=current_user.id)
    base_url = get_settings().app_base_url.rstrip("/")
    tok = vs["voice_token"]
    vs["turn_url"] = f"{base_url}/voice/turn/{tok}"
    vs["events_url"] = f"{base_url}/voice/events/{tok}"
    vs["account"] = await get_account()
    return vs


@router.post("/voice/calls/{call_id}/callback")
async def trigger_manager_voice_callback(call_id: str, current_user: ManagerUser) -> dict[str, Any]:
    """Place an outbound callback call for a guest who requested a callback."""
    from app.db import db_manager
    from app.platform import get_hotel_by_id
    from app.voice_service import place_callback_call

    ensure_not_support_view(current_user)
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    return await place_callback_call(
        get_user_tenant_db(current_user), hotel_doc, call_id=call_id, actor_id=current_user.id
    )


@router.get("/voice/outbox")
async def list_manager_voice_outbox(current_user: ManagerUser) -> list[dict[str, Any]]:
    """List SMS/email links generated during voice calls (including undelivered
    queued_for_desk links).
    """
    db = get_user_tenant_db(current_user)
    docs = await db["voice_outbox"].find({}).sort("created_at", -1).to_list(length=200)
    return [
        {
            "id": str(d["_id"]),
            "call_id": d.get("call_id", ""),
            "caller_masked": d.get("caller_masked", ""),
            "channel": d.get("channel", "sms"),
            "link_url": d.get("link_url", ""),
            "summary": d.get("summary", ""),
            "status": d.get("status", "queued_for_desk"),
            "provider": d.get("provider", ""),
            "created_at": d["created_at"].isoformat()
            if isinstance(d.get("created_at"), datetime)
            else None,
        }
        for d in docs
    ]


@router.post("/voice/outbox/{outbox_id}/mark-sent")
async def mark_voice_outbox_sent(outbox_id: str, current_user: ManagerUser) -> dict[str, Any]:
    """Mark a queued_for_desk outbox link as manually sent by the front desk."""
    ensure_not_support_view(current_user)
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(outbox_id, "OutboxItem")
    now = datetime.now(UTC)
    res = await db["voice_outbox"].update_one(
        {"_id": oid},
        {"$set": {"status": "sent_by_desk", "sent_by": current_user.id, "updated_at": now}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outbox item not found")
    await record_audit_event(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        action="voice.outbox_marked_sent",
        task_id=outbox_id,
    )
    return {"ok": True, "id": outbox_id, "status": "sent_by_desk"}
