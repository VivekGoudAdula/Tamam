"""Public (unauthenticated) hotel page, photo serving, lead capture, and concierge routes."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status

from app.booking_service import (
    cancel_manage_booking,
    cancel_public_booking,
    create_booking_hold,
    get_manage_booking_ics,
    get_manage_booking_payload,
    get_public_booking_by_token,
    resend_manage_confirmation,
    search_availability,
)
from app.concierge_agent import run_public_concierge
from app.db import db_manager
from app.payment_service import create_booking_payment_link, get_public_payment_status
from app.public_service import (
    check_rate_limit,
    create_public_lead,
    get_public_hotel_payload,
    get_public_photo_bytes,
    list_published_hotels,
    resolve_published_hotel_by_slug,
)
from app.schemas import (
    FeedbackSubmitRequest,
    PublicBookingCancelRequest,
    PublicCallbackCreateRequest,
    PublicConciergeRequest,
    PublicHoldCreateRequest,
    PublicLeadCreateRequest,
    PublicTableBookingCreateRequest,
    TableBookingCancelRequest,
)
from app.table_booking_service import (
    cancel_public_table_booking,
    create_table_booking,
    get_public_table_booking,
    search_tables,
)

router = APIRouter(prefix="/public", tags=["public"])


def _require_module(hotel: dict[str, Any], module_name: str) -> None:
    """Return 404 when a hotel module is disabled."""
    modules = hotel.get("modules") or {}
    if not modules.get(module_name, False):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


@router.get("/hotels")
async def read_public_hotels(response: Response) -> dict[str, Any]:
    """Return all active and published hotels for the public directory."""
    raw_db = db_manager.get_database()
    hotels = await list_published_hotels(raw_db)
    response.headers["Cache-Control"] = "public, max-age=60"
    return {"hotels": hotels}


@router.get("/hotels/{slug}")
async def read_public_hotel(slug: str, response: Response) -> dict[str, Any]:
    """Return public hotel details, gallery, room types, dining, and public FAQs."""
    raw_db = db_manager.get_database()
    payload = await get_public_hotel_payload(raw_db, slug)
    response.headers["Cache-Control"] = "public, max-age=60"
    return payload


@router.get("/photos/{photo_id}")
async def read_public_photo(
    photo_id: str,
    response: Response,
    size: Literal["thumb", "medium", "large"] = Query(default="large"),
) -> Response:
    """Serve a WebP photo only if its owning hotel is active and published."""
    raw_db = db_manager.get_database()
    result = await get_public_photo_bytes(raw_db, photo_id, size=size)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found")
    data, content_type = result
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.post("/hotels/{slug}/leads", status_code=status.HTTP_201_CREATED)
async def submit_public_lead(
    slug: str, payload: PublicLeadCreateRequest, request: Request
) -> dict[str, Any]:
    """Validate, rate-limit, and store a visitor enquiry for a published hotel."""
    ip = _client_ip(request)
    check_rate_limit(f"lead:ip:{ip}", limit=5, window_seconds=60)
    raw_db = db_manager.get_database()
    hotel, tdb, _ = await resolve_published_hotel_by_slug(raw_db, slug)
    _require_module(hotel, "leads_concierge")
    return await create_public_lead(tdb, payload.model_dump())


@router.post("/hotels/{slug}/concierge")
async def ask_public_concierge(
    slug: str, payload: PublicConciergeRequest, request: Request
) -> dict[str, Any]:
    """Run the read-only Ask Tamam concierge for a published hotel."""
    ip = _client_ip(request)
    check_rate_limit(f"concierge:ip:{ip}", limit=20, window_seconds=60)
    check_rate_limit(f"concierge:sess:{payload.session_id}", limit=12, window_seconds=60)

    raw_db = db_manager.get_database()
    hotel, tdb, _ = await resolve_published_hotel_by_slug(raw_db, slug)
    _require_module(hotel, "leads_concierge")
    return await run_public_concierge(
        raw_db,
        tdb,
        hotel_id=hotel["id"],
        session_id=payload.session_id,
        message=payload.message,
        language=payload.language,
    )


@router.get("/hotels/{slug}/availability")
async def check_public_availability(
    slug: str,
    request: Request,
    check_in: str = Query(..., min_length=10, max_length=10),
    check_out: str = Query(..., min_length=10, max_length=10),
    adults: int = Query(default=2, ge=1, le=20),
    children: int = Query(default=0, ge=0, le=20),
) -> dict[str, Any]:
    """Search real-time room availability and pricing for a published hotel."""
    ip = _client_ip(request)
    check_rate_limit(f"avail:ip:{ip}", limit=30, window_seconds=60)
    raw_db = db_manager.get_database()
    hotel, tdb, _ = await resolve_published_hotel_by_slug(raw_db, slug)
    _require_module(hotel, "booking")
    return await search_availability(
        tdb,
        hotel["id"],
        check_in_str=check_in,
        check_out_str=check_out,
        adults=adults,
        children=children,
    )


@router.post("/hotels/{slug}/holds", status_code=status.HTTP_201_CREATED)
async def create_public_hold(
    slug: str, payload: PublicHoldCreateRequest, request: Request
) -> dict[str, Any]:
    """Place a 15-minute hold on an available room for a published hotel."""
    ip = _client_ip(request)
    raw_db = db_manager.get_database()
    hotel, tdb, _ = await resolve_published_hotel_by_slug(raw_db, slug)
    _require_module(hotel, "booking")
    return await create_booking_hold(
        raw_db,
        tdb,
        hotel["id"],
        payload.model_dump(),
        client_ip=ip,
    )


@router.get("/bookings/{token}")
async def read_public_booking(token: str) -> dict[str, Any]:
    """Fetch a held/confirmed/cancelled/expired booking by its secret token."""
    raw_db = db_manager.get_database()
    return await get_public_booking_by_token(raw_db, token)


@router.post("/bookings/{token}/pay")
async def start_booking_payment(token: str, request: Request) -> dict[str, Any]:
    """Create or return the single Cashfree Payment Link for an active held booking."""
    ip = _client_ip(request)
    check_rate_limit(f"pay:ip:{ip}", limit=15, window_seconds=60)
    check_rate_limit(f"pay:tok:{token}", limit=10, window_seconds=60)
    raw_db = db_manager.get_database()
    origin = request.headers.get("origin")
    if not origin:
        ref = request.headers.get("referer") or ""
        if ref.startswith(("https://", "http://")):
            from urllib.parse import urlparse

            parsed = urlparse(ref)
            if parsed.scheme and parsed.netloc:
                origin = f"{parsed.scheme}://{parsed.netloc}"
    return await create_booking_payment_link(raw_db, token, origin_base=origin)


@router.get("/bookings/{token}/payment-status")
async def poll_booking_payment_status(token: str, request: Request) -> dict[str, Any]:
    """Poll server-verified payment & booking status (never trusts redirect params)."""
    ip = _client_ip(request)
    check_rate_limit(f"pay_status:ip:{ip}", limit=40, window_seconds=60)
    raw_db = db_manager.get_database()
    return await get_public_payment_status(raw_db, token)


@router.post("/bookings/{token}/email-link")
async def email_booking_payment_link(token: str, request: Request) -> dict[str, str]:
    """Send the booking/payment link to the email entered on the hold."""
    from app.booking_service import _resolve_booking_by_token, dispatch_booking_email
    from app.config import get_settings

    ip = _client_ip(request)
    check_rate_limit(f"email_link:ip:{ip}", limit=5, window_seconds=300)
    check_rate_limit(f"email_link:tok:{token}", limit=3, window_seconds=300)
    raw_db = db_manager.get_database()
    doc, tdb, hotel = await _resolve_booking_by_token(raw_db, token)
    base = get_settings().app_base_url.strip().rstrip("/") or "http://localhost:5173"
    pay_url = f"{base}/bookings/{token}"
    delivery = await dispatch_booking_email(
        tdb,
        hotel["id"],
        doc,
        email_type="payment_link",
        include_ics=False,
    )
    return {"status": delivery, "link": pay_url}


@router.get("/hotels/{slug}/concierge/session/{session_id}/booking")
async def poll_concierge_session_booking(
    slug: str, session_id: str, request: Request
) -> dict[str, Any]:
    """Return live hold/payment/confirmation status bound to a concierge session (no LLM)."""
    from app.booking_service import _serialize_booking, expire_stale_holds

    ip = _client_ip(request)
    check_rate_limit(f"concierge_poll:ip:{ip}", limit=60, window_seconds=60)
    raw_db = db_manager.get_database()
    hotel, tdb, _ = await resolve_published_hotel_by_slug(raw_db, slug)
    _require_module(hotel, "booking")
    await expire_stale_holds(tdb)
    doc = await tdb["bookings"].find_one(
        {"concierge_session_id": session_id.strip(), "status": {"$ne": "cancelled"}},
        sort=[("created_at", -1)],
    )
    cb_doc = await tdb["callback_requests"].find_one(
        {"session_id": session_id.strip(), "status": {"$in": ["queued", "calling", "in_call", "completed"]}},
        sort=[("created_at", -1)],
    )
    voice_cards = list((cb_doc or {}).get("cards") or [])
    callback_id = str(cb_doc["_id"]) if cb_doc else None
    if doc is None:
        return {
            "found": False,
            "booking": None,
            "payment": None,
            "voice_cards": voice_cards,
            "callback_id": callback_id,
        }
    payment_doc = await tdb["payments"].find_one(
        {"booking_id": str(doc["_id"])}, sort=[("created_at", -1)]
    )
    if payment_doc and payment_doc.get("status") in ("created", "pending"):
        from app.payment_service import sync_payment_from_provider

        payment_doc = await sync_payment_from_provider(tdb, doc, payment_doc)
        doc = await tdb["bookings"].find_one({"_id": doc["_id"]}) or doc
    if doc.get("status") == "cancelled":
        return {
            "found": False,
            "booking": None,
            "payment": None,
            "voice_cards": voice_cards,
            "callback_id": callback_id,
        }
    from app.payment_service import serialize_payment

    return {
        "found": True,
        "booking": _serialize_booking(doc, mask_contact=True),
        "payment": serialize_payment(payment_doc, mask_provider_ref=True) if payment_doc else None,
        "voice_cards": voice_cards,
        "callback_id": callback_id,
    }


@router.post("/bookings/{token}/cancel")
async def cancel_booking_by_token(
    token: str, payload: PublicBookingCancelRequest | None = None
) -> dict[str, Any]:
    """Cancel a held or confirmed booking."""
    raw_db = db_manager.get_database()
    return await cancel_public_booking(
        raw_db, token, reason=payload.reason if payload else ""
    )


@router.get("/manage/{token}")
async def read_manage_booking(token: str) -> dict[str, Any]:
    """Return booking management details, timeline, refund quote, and stay link."""
    raw_db = db_manager.get_database()
    return await get_manage_booking_payload(raw_db, token)


@router.get("/manage/{token}/ics")
async def download_manage_ics(token: str) -> Response:
    """Download .ics calendar invite for a managed booking."""
    raw_db = db_manager.get_database()
    ics_bytes, filename = await get_manage_booking_ics(raw_db, token)
    return Response(
        content=ics_bytes,
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/manage/{token}/resend")
async def resend_manage_email(token: str, request: Request) -> dict[str, str]:
    """Rate-limited resend of booking confirmation email from /b/:token."""
    ip = _client_ip(request)
    check_rate_limit(f"resend:ip:{ip}", limit=6, window_seconds=3600)
    check_rate_limit(f"resend:tok:{token}", limit=3, window_seconds=3600)
    raw_db = db_manager.get_database()
    return await resend_manage_confirmation(raw_db, token)


@router.post("/manage/{token}/cancel")
async def cancel_managed_booking(
    token: str, payload: PublicBookingCancelRequest | None = None
) -> dict[str, Any]:
    """Cancel booking from /b/:token, trigger policy-based automatic refund, and email guest."""
    raw_db = db_manager.get_database()
    return await cancel_manage_booking(
        raw_db, token, reason=payload.reason if payload else ""
    )


@router.get("/hotels/{slug}/tables/availability")
async def public_table_availability(
    slug: str,
    request: Request,
    date: str = Query(...),
    party_size: int = Query(2, ge=1, le=50),
    restaurant: str | None = Query(None),
    time: str | None = Query(None),
) -> dict[str, Any]:
    """Return available restaurant slots and alternatives for a published hotel."""
    ip = _client_ip(request)
    check_rate_limit(f"tbl_avail:ip:{ip}", limit=40, window_seconds=60)
    raw_db = db_manager.get_database()
    hotel, tdb, _ = await resolve_published_hotel_by_slug(raw_db, slug)
    _require_module(hotel, "tables")
    return await search_tables(
        tdb,
        hotel,
        date_str=date,
        party_size=party_size,
        restaurant_query=restaurant,
        time_str=time,
    )


@router.post("/hotels/{slug}/table-bookings", status_code=status.HTTP_201_CREATED)
async def create_public_table_booking(
    slug: str,
    payload: PublicTableBookingCreateRequest,
    request: Request,
) -> dict[str, Any]:
    """Create a public or concierge-assisted restaurant table booking."""
    if payload.website.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid request.")
    ip = _client_ip(request)
    raw_db = db_manager.get_database()
    hotel, tdb, _ = await resolve_published_hotel_by_slug(raw_db, slug)
    _require_module(hotel, "tables")
    return await create_table_booking(
        tdb,
        hotel,
        restaurant_id=payload.restaurant_id,
        date_str=payload.date,
        time_str=payload.time,
        party_size=payload.party_size,
        guest_name=payload.name,
        guest_email=payload.email,
        guest_phone=payload.phone,
        notes=payload.notes,
        source=payload.source,
        session_id=payload.concierge_session_id,
        language=payload.language,
        ip_address=ip,
        actor="guest",
    )


@router.get("/table-bookings/{token}")
async def read_public_table_booking(token: str) -> dict[str, Any]:
    """Return public table booking details for /t/:token."""
    raw_db = db_manager.get_database()
    return await get_public_table_booking(raw_db, token)


@router.post("/table-bookings/{token}/cancel")
async def cancel_public_table_booking_route(
    token: str,
    payload: TableBookingCancelRequest | None = None,
) -> dict[str, Any]:
    """Cancel a public table booking from /t/:token before the cutoff."""
    raw_db = db_manager.get_database()
    return await cancel_public_table_booking(
        raw_db, token, reason=payload.reason if payload else ""
    )


@router.get("/feedback/{token}")
async def read_public_feedback_form(token: str) -> dict[str, Any]:
    """Return public /f/:token feedback form state."""
    from app.checkout_feedback_service import get_public_feedback_form

    raw_db = db_manager.get_database()
    return await get_public_feedback_form(raw_db, token)


@router.post("/feedback/{token}")
async def submit_public_feedback_route(
    token: str,
    payload: FeedbackSubmitRequest,
    request: Request,
) -> dict[str, Any]:
    """Submit or edit (within 24h) public guest feedback at /f/:token."""
    from app.checkout_feedback_service import submit_public_feedback

    ip = _client_ip(request)
    check_rate_limit(f"feedback:ip:{ip}", limit=20, window_seconds=3600)
    raw_db = db_manager.get_database()
    return await submit_public_feedback(raw_db, token, payload.model_dump())


@router.post("/hotels/{slug}/callbacks", status_code=status.HTTP_201_CREATED)
async def create_public_callback_route(
    slug: str,
    payload: PublicCallbackCreateRequest,
    request: Request,
) -> dict[str, Any]:
    """Request an agent-initiated callback call from the public hotel page."""
    from app.callback_service import create_and_place_callback

    raw_db = db_manager.get_database()
    hotel_doc, tdb, _pub_settings = await resolve_published_hotel_by_slug(raw_db, slug)
    return await create_and_place_callback(
        tdb,
        hotel_doc,
        phone=payload.phone,
        language=payload.language,
        topic=payload.topic,
        first_name=payload.first_name,
        consent=payload.consent,
        client_ip=_client_ip(request),
        session_id=payload.session_id,
        honeypot=payload.website,
    )


@router.get("/hotels/{slug}/callbacks/{callback_id}")
async def read_public_callback_status(slug: str, callback_id: str) -> dict[str, Any]:
    """Poll public callback status and live cards."""
    from app.callback_service import get_callback_status

    raw_db = db_manager.get_database()
    _hotel_doc, tdb, _pub_settings = await resolve_published_hotel_by_slug(raw_db, slug)
    return await get_callback_status(tdb, callback_id)


@router.post("/hotels/{slug}/callbacks/{callback_id}/cancel")
async def cancel_public_callback_route(slug: str, callback_id: str) -> dict[str, Any]:
    """Cancel a queued/calling public callback request."""
    from app.callback_service import cancel_callback_request

    raw_db = db_manager.get_database()
    _hotel_doc, tdb, _pub_settings = await resolve_published_hotel_by_slug(raw_db, slug)
    return await cancel_callback_request(
        tdb, callback_id, actor_id="visitor"
    )
