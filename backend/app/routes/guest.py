"""Guest request and AI chat endpoints for the logged-in guest."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.agent import run_guest_agent
from app.db import db_manager
from app.dependencies import (
    ACTIVE_STAY_STATUSES,
    get_user_tenant_db,
    require_role,
    reservation_expiry,
)
from app.safety import redact_pii
from app.schemas import (
    GuestCallbackCreateRequest,
    GuestChatRequest,
    GuestEarlyDepartureRequest,
    GuestLanguageUpdate,
    GuestRequestCreate,
    GuestStayExtensionRequest,
    GuestTableBookingCreateRequest,
    TaskActionNote,
    UserOut,
)
from app.task_service import (
    confirm_guest_task,
    create_task_record,
    format_reopened_reply,
    parse_object_id,
    record_audit_event,
    report_guest_issue,
    serialize_task,
)

router = APIRouter(prefix="/guest", tags=["guest"])

GuestUser = Annotated[UserOut, Depends(require_role("guest"))]
VALID_REPLY_LANGUAGES = {"en", "ar", "hi", "ru"}


async def _get_active_reservation(db: Any, current_user: UserOut) -> dict[str, Any] | None:
    """Resolve the active reservation for a stay-bound guest (including 2h post-checkout window)."""
    allowed = ACTIVE_STAY_STATUSES | {"checked_out"}
    try:
        res_doc = await db["reservations"].find_one({"_id": ObjectId(current_user.id)})
    except Exception:
        res_doc = None
    if res_doc is None:
        res_doc = await db["reservations"].find_one(
            {"guest_email": current_user.email, "status": {"$in": list(allowed)}}
        )
    if res_doc is None or res_doc.get("status") not in allowed:
        return None
    now = datetime.now(UTC)
    if res_doc.get("status") == "checked_out":
        co_at = res_doc.get("checked_out_at")
        if isinstance(co_at, datetime):
            co_utc = co_at.replace(tzinfo=UTC) if co_at.tzinfo is None else co_at.astimezone(UTC)
            if now <= co_utc + timedelta(hours=2):
                return res_doc
    if now > await reservation_expiry(db, res_doc, current_user.hotel_timezone):
        return None
    return res_doc


async def _resolve_reply_language(db: Any, current_user: UserOut) -> str:
    """Resolve the guest's reply_language from their stay reservation or profile."""
    try:
        res_doc = await db["reservations"].find_one({"_id": ObjectId(current_user.id)})
        if res_doc and res_doc.get("reply_language") in VALID_REPLY_LANGUAGES:
            return str(res_doc["reply_language"])
    except Exception:
        pass

    guest_doc = await db["guests"].find_one({"email": current_user.email})
    if guest_doc:
        lang = guest_doc.get("reply_language") or guest_doc.get("preferred_language")
        if lang in VALID_REPLY_LANGUAGES:
            return str(lang)

    user_doc = await db["users"].find_one({"_id": ObjectId(current_user.id)})
    if user_doc:
        lang = user_doc.get("reply_language")
        if lang in VALID_REPLY_LANGUAGES:
            return str(lang)

    return "en"


def _serialize_chat_message(doc: dict[str, Any]) -> dict[str, Any]:
    """Convert a chat_messages document into a JSON-serializable dict."""
    return {
        "id": str(doc["_id"]),
        "client_message_id": doc.get("client_message_id"),
        "role": doc["role"],
        "content": doc["content"],
        "tasks_created": doc.get("tasks_created", []),
        "table_cards": doc.get("table_cards", []),
        "checkout_cards": doc.get("checkout_cards", []),
        "extension_cards": doc.get("extension_cards", []),
        "early_departure_cards": doc.get("early_departure_cards", []),
        "channel": doc.get("channel", "web"),
        "created_at": doc["created_at"].isoformat(),
    }


@router.get("/stay-info")
async def get_stay_info(current_user: GuestUser) -> dict[str, Any]:
    """Return stay mode, hotel details, booking summary, balance, info entries, and pre-
    arrival state.
    """
    from app.checkout_feedback_service import compute_stay_balance
    from app.hotel_setup_service import get_hotel_profile
    from app.security import unseal_token

    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Stay session is no longer active.",
        )
    profile = await get_hotel_profile(db, current_user.hotel_id or "")
    ci = reservation.get("check_in")
    co = reservation.get("check_out")
    booking_code = str(reservation.get("booking_code") or "").strip()
    booking_doc = (
        await db["bookings"].find_one({"code": booking_code})
        if booking_code
        else await db["bookings"].find_one({"reservation_id": str(reservation["_id"])})
    )
    balance = await compute_stay_balance(db, reservation)

    manage_token = None
    policy_text = ""
    free_cancel_deadline = None
    if booking_doc:
        if booking_doc.get("manage_token_enc"):
            try:
                manage_token = unseal_token(booking_doc["manage_token_enc"])
            except Exception:
                manage_token = None
        pol = booking_doc.get("policy_snapshot") or {}
        policy_text = str(pol.get("policy_text") or "")
        dl = pol.get("free_cancellation_deadline")
        free_cancel_deadline = (
            dl.isoformat() if isinstance(dl, datetime) else (str(dl) if dl else None)
        )

    fb_doc = await db["feedback_requests"].find_one({"reservation_id": str(reservation["_id"])})
    feedback_token = None
    if fb_doc and fb_doc.get("token_sealed"):
        try:
            feedback_token = unseal_token(fb_doc["token_sealed"])
        except Exception:
            feedback_token = None

    info_docs = (
        await db["hotel_info"].find({"public": {"$ne": False}}).sort("title", 1).to_list(length=30)
    )
    info_entries = [
        {"id": str(d["_id"]), "title": d.get("title", ""), "text": d.get("text", "")}
        for d in info_docs
    ]
    rest_docs = await db["restaurants"].find({}).sort("name", 1).to_list(length=20)
    restaurants = [
        {"id": str(r["_id"]), "name": r.get("name", ""), "cuisine": r.get("cuisine", "")}
        for r in rest_docs
    ]

    return {
        "stay_status": reservation.get("status", "in_house"),
        "booking_code": booking_code,
        "room_number": reservation.get("room_number", ""),
        "room_type": reservation.get("room_type")
        or (booking_doc.get("room_type") if booking_doc else "")
        or "",
        "adults": int(
            reservation.get("adults") or (booking_doc.get("adults") if booking_doc else 1) or 1
        ),
        "children": int(
            reservation.get("children") or (booking_doc.get("children") if booking_doc else 0) or 0
        ),
        "check_in": ci.date().isoformat() if isinstance(ci, datetime) else str(ci or ""),
        "check_out": co.date().isoformat() if isinstance(co, datetime) else str(co or ""),
        "check_in_time": profile.get("check_in_time", "15:00"),
        "check_out_time": profile.get("check_out_time", "12:00"),
        "hotel_name": profile.get("name", current_user.hotel_name or ""),
        "hotel_phone": profile.get("phone", ""),
        "hotel_address": profile.get("address", ""),
        "hotel_city": profile.get("city", ""),
        "hotel_country": profile.get("country", ""),
        "hotel_timezone": profile.get("timezone", "Asia/Dubai"),
        "currency": profile.get("currency", balance.get("currency", "")),
        "balance": balance,
        "cancellation_policy_text": policy_text,
        "free_cancellation_deadline": free_cancel_deadline,
        "manage_token": manage_token,
        "feedback_token": feedback_token,
        "info_entries": info_entries,
        "restaurants": restaurants,
        "pre_arrival": {
            "arrival_time": reservation.get("arrival_time")
            or (booking_doc.get("arrival_time") if booking_doc else "")
            or "",
            "special_requests": reservation.get("special_requests")
            or (booking_doc.get("special_requests") if booking_doc else "")
            or "",
            "airport_pickup": bool(reservation.get("airport_pickup", False)),
            "online_check_in": bool(reservation.get("online_check_in", False)),
        },
    }


@router.patch("/pre-arrival")
async def update_guest_pre_arrival(
    payload: dict[str, Any],
    current_user: GuestUser,
) -> dict[str, Any]:
    """Update guest pre-arrival checklist items on the stay reservation."""
    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Stay session is no longer active.",
        )
    updates: dict[str, Any] = {"updated_at": datetime.now(UTC)}
    if "arrival_time" in payload:
        updates["arrival_time"] = str(payload["arrival_time"] or "")[:40]
    if "special_requests" in payload:
        updates["special_requests"] = str(payload["special_requests"] or "")[:500]
    if "airport_pickup" in payload:
        updates["airport_pickup"] = bool(payload["airport_pickup"])
    if "online_check_in" in payload:
        updates["online_check_in"] = bool(payload["online_check_in"])
    await db["reservations"].update_one({"_id": reservation["_id"]}, {"$set": updates})
    fresh = await db["reservations"].find_one({"_id": reservation["_id"]}) or reservation
    return {
        "arrival_time": fresh.get("arrival_time", ""),
        "special_requests": fresh.get("special_requests", ""),
        "airport_pickup": bool(fresh.get("airport_pickup", False)),
        "online_check_in": bool(fresh.get("online_check_in", False)),
    }


@router.post("/requests", status_code=status.HTTP_201_CREATED)
async def create_guest_request(
    payload: GuestRequestCreate,
    current_user: GuestUser,
) -> dict[str, Any]:
    """Create a task from a guest's free-text request using their in-house room."""
    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active stay reservation found",
        )

    text = payload.text.strip()
    title = text if len(text) <= 80 else f"{text[:77]}..."
    return await create_task_record(
        db,
        title=title,
        description=text,
        department="front_desk",
        priority="normal",
        room=reservation["room_number"],
        guest_id=current_user.id,
        created_by=current_user.id,
        source="guest",
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type="user",
        audit_note=f"Guest request from room {reservation['room_number']}",
    )


@router.get("/requests")
async def list_guest_requests(current_user: GuestUser) -> list[dict[str, Any]]:
    """List only the logged-in guest's own requests."""
    db = get_user_tenant_db(current_user)
    cursor = db["tasks"].find({"guest_id": current_user.id}).sort("created_at", -1)
    return [serialize_task(doc) async for doc in cursor]


@router.post("/requests/{task_id}/confirm")
async def guest_confirm_request(
    task_id: str,
    current_user: GuestUser,
) -> dict[str, Any]:
    """Confirm that a completed guest request was resolved."""
    db = get_user_tenant_db(current_user)
    return await confirm_guest_task(
        db,
        task_id=task_id,
        guest_id=current_user.id,
        actor_type="user",
    )


@router.post("/requests/{task_id}/report-issue")
async def guest_report_issue(
    task_id: str,
    current_user: GuestUser,
    payload: TaskActionNote | None = None,
) -> dict[str, Any]:
    """Reopen a completed guest request when the guest reports it was not resolved."""
    db = get_user_tenant_db(current_user)
    note = payload.note if payload else None
    task = await report_guest_issue(
        db,
        task_id=task_id,
        guest_id=current_user.id,
        note=note,
        actor_type="user",
    )
    reply_language = await _resolve_reply_language(db, current_user)
    await db["chat_messages"].insert_one(
        {
            "guest_id": current_user.id,
            "role": "assistant",
            "content": format_reopened_reply(reply_language),
            "tasks_created": [],
            "created_at": datetime.now(UTC),
        }
    )
    return task


@router.post("/requests/{task_id}/cancel")
async def guest_cancel_request(
    task_id: str,
    current_user: GuestUser,
) -> dict[str, Any]:
    """Allow a guest to cancel their own open (unacknowledged) request."""
    db = get_user_tenant_db(current_user)
    oid = parse_object_id(task_id)
    doc = await db["tasks"].find_one({"_id": oid, "guest_id": current_user.id})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found")
    if doc.get("status") != "open":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only open requests that have not been acknowledged can be cancelled.",
        )
    now = datetime.now(UTC)
    await db["tasks"].update_one(
        {"_id": oid, "guest_id": current_user.id, "status": "open"},
        {
            "$set": {
                "status": "cancelled",
                "cancel_reason": "Cancelled by guest",
                "cancelled_at": now,
                "updated_at": now,
            }
        },
    )
    await record_audit_event(
        db,
        task_id=task_id,
        event_type="task.cancelled_by_guest",
        actor_id=current_user.id,
        actor_role="guest",
        actor_type="user",
        details={"title": doc.get("title", "")},
    )
    updated = await db["tasks"].find_one({"_id": oid}) or doc
    return serialize_task(updated)


@router.post("/chat")
async def post_guest_chat(
    payload: GuestChatRequest,
    current_user: GuestUser,
) -> dict[str, Any]:
    """Send a chat message to Tamam Agent v1 and return the reply and created tasks."""
    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active stay reservation found",
        )

    reply_language = await _resolve_reply_language(db, current_user)
    guest_doc = await db["guests"].find_one({"email": current_user.email})
    tier = guest_doc.get("tier", "none") if guest_doc else "none"
    first_name = current_user.name.strip().split()[0] if current_user.name.strip() else "Guest"
    room = reservation["room_number"]
    message_text = payload.message.strip()
    client_msg_id = (payload.client_message_id or "").strip() or None
    if client_msg_id:
        existing_user = await db["chat_messages"].find_one(
            {"guest_id": current_user.id, "role": "user", "client_message_id": client_msg_id}
        )
        if existing_user is not None:
            existing_assistant = await db["chat_messages"].find_one(
                {
                    "guest_id": current_user.id,
                    "role": "assistant",
                    "reply_to_client_message_id": client_msg_id,
                }
            )
            if existing_assistant is not None:
                return {
                    "id": str(existing_assistant["_id"]),
                    "client_message_id": client_msg_id,
                    "reply": existing_assistant.get("content", ""),
                    "tasks_created": existing_assistant.get("tasks_created", []),
                    "table_cards": existing_assistant.get("table_cards", []),
                    "checkout_cards": existing_assistant.get("checkout_cards", []),
                    "extension_cards": existing_assistant.get("extension_cards", []),
                    "early_departure_cards": existing_assistant.get("early_departure_cards", []),
                }

    # Fetch recent chat history for context (never includes other guests).
    history_cursor = (
        db["chat_messages"].find({"guest_id": current_user.id}).sort("created_at", -1).limit(6)
    )
    recent_docs = [doc async for doc in history_cursor]
    recent_docs.reverse()
    history = [{"role": d["role"], "content": d["content"]} for d in recent_docs]

    result = await run_guest_agent(
        db,
        guest_id=current_user.id,
        guest_name=current_user.name,
        first_name=first_name,
        room=room,
        tier=tier,
        reply_language=reply_language,
        message=message_text,
        history=history,
    )

    user_ts = datetime.now(UTC)
    assistant_ts = datetime.now(UTC)
    task_chips = [{"id": t["id"], "title": t["title"]} for t in result["tasks_created"]]

    res = await db["chat_messages"].insert_many(
        [
            {
                "guest_id": current_user.id,
                "client_message_id": client_msg_id,
                "role": "user",
                "content": redact_pii(message_text),
                "tasks_created": [],
                "channel": "web",
                "created_at": user_ts,
            },
            {
                "guest_id": current_user.id,
                "reply_to_client_message_id": client_msg_id,
                "role": "assistant",
                "content": redact_pii(result["reply"]),
                "tasks_created": task_chips,
                "table_cards": result.get("table_cards", []),
                "checkout_cards": result.get("checkout_cards", []),
                "extension_cards": result.get("extension_cards", []),
                "early_departure_cards": result.get("early_departure_cards", []),
                "channel": "web",
                "created_at": assistant_ts,
            },
        ]
    )

    return {
        "id": str(res.inserted_ids[1]),
        "client_message_id": client_msg_id,
        "reply": result["reply"],
        "tasks_created": result["tasks_created"],
        "table_cards": result.get("table_cards", []),
        "checkout_cards": result.get("checkout_cards", []),
        "extension_cards": result.get("extension_cards", []),
        "early_departure_cards": result.get("early_departure_cards", []),
    }


@router.get("/chat")
async def get_guest_chat_history(current_user: GuestUser) -> list[dict[str, Any]]:
    """Return the logged-in guest's own chat history chronologically."""
    db = get_user_tenant_db(current_user)
    cursor = db["chat_messages"].find({"guest_id": current_user.id}).sort("created_at", 1)
    return [_serialize_chat_message(doc) async for doc in cursor]


@router.get("/language")
async def get_guest_language(current_user: GuestUser) -> dict[str, str]:
    """Return the logged-in guest's current reply_language."""
    db = get_user_tenant_db(current_user)
    reply_language = await _resolve_reply_language(db, current_user)
    return {"reply_language": reply_language}


@router.patch("/language")
async def update_guest_language(
    payload: GuestLanguageUpdate,
    current_user: GuestUser,
) -> dict[str, str]:
    """Persist the logged-in guest's chosen reply_language."""
    db = get_user_tenant_db(current_user)
    await db["reservations"].update_one(
        {"_id": ObjectId(current_user.id)},
        {"$set": {"reply_language": payload.reply_language}},
    )
    await db["users"].update_one(
        {"_id": ObjectId(current_user.id)},
        {"$set": {"reply_language": payload.reply_language}},
    )
    await db["guests"].update_one(
        {"email": current_user.email},
        {"$set": {"reply_language": payload.reply_language}},
    )
    return {"reply_language": payload.reply_language}


@router.post("/table-bookings", status_code=status.HTTP_201_CREATED)
async def create_in_stay_table_booking(
    payload: GuestTableBookingCreateRequest,
    current_user: GuestUser,
) -> dict[str, Any]:
    """Commit a 1-click in-stay restaurant table booking using the active stay session."""
    from app.platform import get_hotel_by_id
    from app.table_booking_service import create_table_booking

    req = payload
    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active stay reservation found",
        )
    reply_language = await _resolve_reply_language(db, current_user)
    raw_db = db_manager.get_database()
    hotel_doc = await get_hotel_by_id(raw_db, current_user.hotel_id or "") or {}
    return await create_table_booking(
        db,
        hotel_doc,
        restaurant_id=req.restaurant_id,
        date_str=req.date,
        time_str=req.time,
        party_size=req.party_size,
        guest_name=current_user.name,
        guest_email=current_user.email or "",
        guest_phone="",
        notes=req.notes,
        source="in_stay",
        reservation_id=str(reservation["_id"]),
        guest_id=current_user.id,
        room_number=reservation.get("room_number", ""),
        language=reply_language,
        actor=current_user.id,
    )


@router.get("/table-bookings")
async def list_in_stay_table_bookings(current_user: GuestUser) -> list[dict[str, Any]]:
    """List table bookings belonging to the logged-in guest."""
    from app.table_booking_service import serialize_table_booking

    db = get_user_tenant_db(current_user)
    cursor = db["table_bookings"].find({"guest_id": current_user.id}).sort("created_at", -1)
    return [serialize_table_booking(doc, mask_contact=False) async for doc in cursor]


@router.get("/checkout-summary")
async def get_guest_checkout_summary(current_user: GuestUser) -> dict[str, Any]:
    """Return checkout eligibility, balance summary, and feedback token if checked out."""
    from app.checkout_feedback_service import compute_stay_balance
    from app.platform import get_hotel_by_id
    from app.security import unseal_token

    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Stay session is no longer active."
        )
    balance = await compute_stay_balance(db, reservation)
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    fb_doc = await db["feedback_requests"].find_one({"reservation_id": str(reservation["_id"])})
    fb_token = None
    if fb_doc and fb_doc.get("token_sealed"):
        try:
            fb_token = unseal_token(fb_doc["token_sealed"])
        except Exception:
            fb_token = None
    return {
        "status": reservation.get("status", "in_house"),
        "room_number": reservation.get("room_number", ""),
        "check_out_time": hotel_doc.get("check_out_time", "12:00"),
        "balance": balance,
        "feedback_token": fb_token,
    }


@router.post("/checkout")
async def guest_self_checkout(current_user: GuestUser) -> dict[str, Any]:
    """Commit guest self-checkout from the stay app."""
    from app.checkout_feedback_service import perform_checkout
    from app.platform import get_hotel_by_id

    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Stay session is no longer active."
        )
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    return await perform_checkout(
        db,
        hotel_doc,
        reservation,
        source="guest",
        actor_id=current_user.id,
        actor_role="guest",
    )


@router.post("/stay-extension", status_code=status.HTTP_201_CREATED)
async def guest_request_stay_extension(
    payload: GuestStayExtensionRequest,
    current_user: GuestUser,
) -> dict[str, Any]:
    """Create a stay extension request (and manager approval or auto-approval) on guest click."""
    from app.platform import get_hotel_by_id
    from app.stay_modification_service import request_extension

    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Stay session is no longer active."
        )
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    return await request_extension(
        db,
        hotel_doc,
        reservation,
        guest_id=current_user.id,
        new_check_out_str=payload.new_check_out,
        target_room_number=payload.target_room_number,
    )


@router.post("/early-departure")
async def guest_confirm_early_departure(
    payload: GuestEarlyDepartureRequest,
    current_user: GuestUser,
) -> dict[str, Any]:
    "Move check-out earlier (running checkout if today) and create refund approval if requested."
    from app.platform import get_hotel_by_id
    from app.stay_modification_service import confirm_early_departure

    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Stay session is no longer active."
        )
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    return await confirm_early_departure(
        db,
        hotel_doc,
        reservation,
        guest_id=current_user.id,
        date_str=payload.date,
        time_str=payload.time,
        request_refund=payload.request_refund,
    )


@router.post("/callbacks", status_code=status.HTTP_201_CREATED)
async def create_guest_callback_route(
    payload: GuestCallbackCreateRequest,
    request: Request,
    current_user: GuestUser,
) -> dict[str, Any]:
    """Request an agent-initiated callback call from the stay app."""
    from app.callback_service import create_and_place_callback
    from app.platform import get_hotel_by_id

    db = get_user_tenant_db(current_user)
    reservation = await _get_active_reservation(db, current_user)
    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Stay session is no longer active."
        )
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}

    phone_to_use = (payload.phone or "").strip()
    if payload.use_booking_phone or not phone_to_use:
        phone_to_use = str(reservation.get("guest_phone") or "").strip()
        if not phone_to_use and reservation.get("booking_code"):
            b_doc = await db["bookings"].find_one({"code": reservation["booking_code"]})
            phone_to_use = str((b_doc or {}).get("guest_phone") or "").strip()
    if not phone_to_use:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No phone number found on your booking. Please enter your phone number.",
        )

    first_name = current_user.name.strip().split()[0] if current_user.name.strip() else "Guest"
    xff = request.headers.get("x-forwarded-for") or ""
    ip = (
        xff.split(",")[0].strip()
        if xff.strip()
        else (request.client.host if request.client else "127.0.0.1")
    )

    return await create_and_place_callback(
        db,
        hotel_doc,
        phone=phone_to_use,
        language=payload.language,
        topic=payload.topic,
        first_name=first_name,
        consent=payload.consent,
        client_ip=ip,
        guest_id=current_user.id,
        reservation_id=str(reservation["_id"]),
        honeypot=payload.website,
    )


@router.get("/callbacks/{callback_id}")
async def read_guest_callback_status(callback_id: str, current_user: GuestUser) -> dict[str, Any]:
    """Poll stay callback status and live cards."""
    from app.callback_service import get_callback_status

    return await get_callback_status(get_user_tenant_db(current_user), callback_id)


@router.post("/callbacks/{callback_id}/cancel")
async def cancel_guest_callback_route(callback_id: str, current_user: GuestUser) -> dict[str, Any]:
    """Cancel a queued/calling stay callback request."""
    from app.callback_service import cancel_callback_request

    return await cancel_callback_request(
        get_user_tenant_db(current_user), callback_id, actor_id=current_user.id
    )
