"""Manager routes for Public Page settings, 3-size WebP gallery, Leads inbox, and Concierge logs."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status

from app.booking_service import (
    get_booking_settings,
    get_manager_booking_detail,
    list_manager_bookings,
    manager_cancel_booking,
    manager_regenerate_booking_links,
    manager_release_hold,
    manager_resend_booking_confirmation,
    update_booking_settings,
)
from app.db import db_manager
from app.dependencies import ensure_not_support_view, get_user_tenant_db, require_role
from app.payment_service import (
    get_payment_settings,
    list_manager_payments,
    manager_refund_payment,
    update_payment_settings,
)
from app.public_service import (
    delete_public_photo,
    download_manager_public_photo,
    get_manager_concierge_overview,
    get_public_page_settings,
    list_manager_leads,
    reorder_public_photos,
    reveal_lead_email,
    update_manager_lead,
    update_public_page_settings,
    upload_public_photo,
)
from app.schemas import (
    BookingSettingsUpdateRequest,
    ManagerBookingActionRequest,
    ManagerLeadUpdateRequest,
    ManagerRefundRequest,
    PaymentSettingsUpdateRequest,
    PhotoReorderRequest,
    PublicPageSettingsUpdateRequest,
    UserOut,
)

router = APIRouter(prefix="/manager", tags=["public-manager"])

ManagerUser = Annotated[UserOut, Depends(require_role("manager"))]


@router.get("/public-page")
async def read_public_page(current_user: ManagerUser) -> dict[str, Any]:
    """Return manager's public page settings and gallery."""
    return await get_public_page_settings(get_user_tenant_db(current_user))


@router.put("/public-page")
async def save_public_page(
    payload: PublicPageSettingsUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Update publish toggle, tagline, about, hero photo, and daily AI budget."""
    ensure_not_support_view(current_user)
    return await update_public_page_settings(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.post("/public-page/photos", status_code=status.HTTP_201_CREATED)
async def add_public_photo(
    current_user: ManagerUser, file: UploadFile = File(...)
) -> dict[str, Any]:
    """Upload a gallery photo resized to 3 WebP variants (<=200KB each)."""
    ensure_not_support_view(current_user)
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty file")
    return await upload_public_photo(
        get_user_tenant_db(current_user),
        file.filename or "gallery.webp",
        raw_bytes,
        actor_id=current_user.id,
    )


@router.put("/public-page/photos/reorder")
async def reorder_gallery(
    payload: PhotoReorderRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Reorder public gallery photos."""
    ensure_not_support_view(current_user)
    return await reorder_public_photos(
        get_user_tenant_db(current_user), payload.photo_ids, actor_id=current_user.id
    )


@router.get("/public-page/photos/{photo_id}")
async def preview_public_photo(
    photo_id: str,
    current_user: ManagerUser,
    size: Literal["thumb", "medium", "large"] = Query(default="medium"),
) -> Response:
    """Serve a gallery photo for manager preview even when unpublished."""
    result = await download_manager_public_photo(get_user_tenant_db(current_user), photo_id, size=size)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found")
    data, content_type = result
    return Response(content=data, media_type=content_type)


@router.delete("/public-page/photos/{photo_id}")
async def remove_public_photo(photo_id: str, current_user: ManagerUser) -> dict[str, Any]:
    """Delete a gallery photo and its 3 WebP variants."""
    ensure_not_support_view(current_user)
    return await delete_public_photo(
        get_user_tenant_db(current_user), photo_id, actor_id=current_user.id
    )


@router.get("/leads")
async def get_leads(
    current_user: ManagerUser,
    status_filter: Literal["new", "contacted", "closed"] | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    """Return hotel leads with masked emails."""
    return await list_manager_leads(get_user_tenant_db(current_user), status_filter)


@router.post("/leads/{lead_id}/reveal")
async def reveal_lead(lead_id: str, current_user: ManagerUser) -> dict[str, str]:
    """Audited reveal of a lead's full email address."""
    ensure_not_support_view(current_user)
    return await reveal_lead_email(
        get_user_tenant_db(current_user), lead_id, actor_id=current_user.id
    )


@router.patch("/leads/{lead_id}")
async def patch_lead(
    lead_id: str, payload: ManagerLeadUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Update lead status and manager notes."""
    ensure_not_support_view(current_user)
    return await update_manager_lead(
        get_user_tenant_db(current_user), lead_id, payload.model_dump(), actor_id=current_user.id
    )


@router.get("/concierge")
async def read_concierge_overview(
    current_user: ManagerUser,
    days: int = Query(default=7, ge=1, le=90),
) -> dict[str, Any]:
    """Return read-only concierge conversations, today's LLM calls vs daily budget, and 7/30d funnel."""
    return await get_manager_concierge_overview(
        db_manager.get_database(), get_user_tenant_db(current_user), days=30 if days >= 30 else 7
    )


@router.get("/booking-settings")
async def read_booking_settings(current_user: ManagerUser) -> dict[str, Any]:
    """Return per-hotel booking settings."""
    return await get_booking_settings(get_user_tenant_db(current_user))


@router.put("/booking-settings")
async def save_booking_settings(
    payload: BookingSettingsUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Update per-hotel booking settings."""
    ensure_not_support_view(current_user)
    return await update_booking_settings(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.get("/bookings")
async def get_bookings(
    current_user: ManagerUser,
    status_filter: Literal["held", "confirmed", "cancelled", "expired"] | None = Query(
        default=None, alias="status"
    ),
    room_type: str | None = Query(default=None),
    code: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    source: Literal["web", "concierge"] | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List hotel bookings with filters."""
    return await list_manager_bookings(
        get_user_tenant_db(current_user),
        status_filter=status_filter,
        room_type=room_type,
        code=code,
        date_from=date_from,
        date_to=date_to,
        source=source,
    )


@router.get("/bookings/{booking_id}")
async def get_booking_detail(booking_id: str, current_user: ManagerUser) -> dict[str, Any]:
    """Return booking details and audit trail."""
    return await get_manager_booking_detail(get_user_tenant_db(current_user), booking_id)


@router.post("/bookings/{booking_id}/release")
async def release_hold(
    booking_id: str, payload: ManagerBookingActionRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Release an active hold with required reason."""
    ensure_not_support_view(current_user)
    return await manager_release_hold(
        get_user_tenant_db(current_user),
        booking_id,
        reason=payload.reason,
        actor_id=current_user.id,
    )


@router.post("/bookings/{booking_id}/cancel")
async def cancel_booking(
    booking_id: str, payload: ManagerBookingActionRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Cancel a held or confirmed booking with required reason and refund choice."""
    ensure_not_support_view(current_user)
    return await manager_cancel_booking(
        get_user_tenant_db(current_user),
        booking_id,
        reason=payload.reason,
        actor_id=current_user.id,
        refund_choice=payload.refund_choice,
    )


@router.post("/bookings/{booking_id}/resend-confirmation")
async def resend_booking_confirmation(
    booking_id: str, current_user: ManagerUser
) -> dict[str, Any]:
    """Resend booking confirmation email to the guest."""
    ensure_not_support_view(current_user)
    return await manager_resend_booking_confirmation(
        get_user_tenant_db(current_user),
        booking_id,
        actor_id=current_user.id,
    )


@router.post("/bookings/{booking_id}/regenerate-links")
async def regenerate_booking_links(
    booking_id: str, current_user: ManagerUser
) -> dict[str, Any]:
    """Regenerate /b/:token and /s/:token links, invalidating old ones."""
    ensure_not_support_view(current_user)
    return await manager_regenerate_booking_links(
        get_user_tenant_db(current_user),
        booking_id,
        actor_id=current_user.id,
    )


@router.get("/payment-settings")
async def read_payment_settings(current_user: ManagerUser) -> dict[str, Any]:
    """Return per-hotel payment settings (Environment: sandbox with live locked)."""
    return await get_payment_settings(get_user_tenant_db(current_user))


@router.put("/payment-settings")
async def save_payment_settings(
    payload: PaymentSettingsUpdateRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Update per-hotel online payment settings."""
    ensure_not_support_view(current_user)
    return await update_payment_settings(
        get_user_tenant_db(current_user), payload.model_dump(), actor_id=current_user.id
    )


@router.get("/payments")
async def get_payments(current_user: ManagerUser) -> list[dict[str, Any]]:
    """List tenant-scoped payment records with masked provider references."""
    return await list_manager_payments(get_user_tenant_db(current_user))


@router.post("/payments/{payment_id}/refund")
async def refund_payment(
    payment_id: str, payload: ManagerRefundRequest, current_user: ManagerUser
) -> dict[str, Any]:
    """Issue a full or partial refund for a paid booking with required reason."""
    ensure_not_support_view(current_user)
    return await manager_refund_payment(
        get_user_tenant_db(current_user),
        payment_id,
        reason=payload.reason,
        amount=payload.amount,
        actor_id=current_user.id,
    )


@router.get("/table-bookings")
async def get_manager_table_bookings(
    current_user: ManagerUser,
    date: str | None = Query(None),
    restaurant_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
) -> dict[str, Any]:
    """List table bookings and per-restaurant slot timelines for the manager portal."""
    from app.platform import get_hotel_by_id
    from app.table_booking_service import list_manager_table_bookings

    tdb = get_user_tenant_db(current_user)
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    return await list_manager_table_bookings(
        tdb,
        hotel_doc,
        date_str=date,
        restaurant_id=restaurant_id,
        status_filter=status_filter,
    )


@router.post("/table-bookings/walk-in", status_code=status.HTTP_201_CREATED)
async def create_manager_walkin_table_booking(
    payload: Any,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Add a walk-in or phone table booking from the manager portal."""
    from app.platform import get_hotel_by_id
    from app.schemas import ManagerWalkInTableBookingRequest
    from app.table_booking_service import create_table_booking

    ensure_not_support_view(current_user)
    req = ManagerWalkInTableBookingRequest.model_validate(payload)
    tdb = get_user_tenant_db(current_user)
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    return await create_table_booking(
        tdb,
        hotel_doc,
        restaurant_id=req.restaurant_id,
        date_str=req.date,
        time_str=req.time,
        party_size=req.party_size,
        guest_name=req.guest_name,
        guest_email=req.guest_email,
        guest_phone=req.guest_phone,
        notes=req.notes,
        source=req.source,
        actor=current_user.id,
        bypass_lead_time=True,
    )


@router.post("/table-bookings/{booking_id}/{action}")
async def run_manager_table_booking_action(
    booking_id: str,
    action: Literal["confirm", "decline", "seat", "complete", "no_show", "cancel"],
    current_user: ManagerUser,
    payload: Any = None,
) -> dict[str, Any]:
    """Run a lifecycle transition on a table booking (confirm/decline/seat/complete/no_show/cancel)."""
    from app.platform import get_hotel_by_id
    from app.schemas import ManagerTableBookingActionRequest
    from app.table_booking_service import manager_table_booking_action

    ensure_not_support_view(current_user)
    req = ManagerTableBookingActionRequest.model_validate(payload or {})
    tdb = get_user_tenant_db(current_user)
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    return await manager_table_booking_action(
        tdb,
        hotel_doc,
        booking_id,
        action,
        reason=req.reason,
        actor=current_user.id,
    )


@router.post("/table-bookings/{booking_id}/move")
async def move_manager_table_booking(
    booking_id: str,
    payload: Any,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Move a table booking to another slot if seats allow."""
    from app.schemas import ManagerTableBookingMoveRequest
    from app.table_booking_service import manager_move_table_booking

    ensure_not_support_view(current_user)
    req = ManagerTableBookingMoveRequest.model_validate(payload)
    tdb = get_user_tenant_db(current_user)
    return await manager_move_table_booking(
        tdb,
        booking_id,
        new_date=req.date,
        new_time=req.time,
        new_restaurant_id=req.restaurant_id,
        actor=current_user.id,
    )


@router.post("/bookings/{booking_id}/checkout")
async def manager_checkout_booking(
    booking_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Check out a guest from the manager Bookings page."""
    from app.checkout_feedback_service import perform_checkout
    from app.platform import get_hotel_by_id
    from app.task_service import parse_object_id

    ensure_not_support_view(current_user)
    tdb = get_user_tenant_db(current_user)
    oid = parse_object_id(booking_id, "Booking")
    booking_doc = await tdb["bookings"].find_one({"_id": oid})
    if not booking_doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
    res_doc = await tdb["reservations"].find_one({"booking_code": booking_doc.get("code")})
    if not res_doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stay reservation not found for this booking.")
    hotel_doc = await get_hotel_by_id(db_manager.get_database(), current_user.hotel_id or "") or {}
    return await perform_checkout(
        tdb,
        hotel_doc,
        res_doc,
        source="manager",
        actor_id=current_user.id,
        actor_role=current_user.role,
    )


@router.post("/bookings/{booking_id}/settle-balance")
async def manager_settle_booking_balance(
    booking_id: str,
    current_user: ManagerUser,
    payload: Any = None,
) -> dict[str, Any]:
    """Mark a booking's remaining balance as settled at the front desk."""
    from app.checkout_feedback_service import settle_booking_balance
    from app.schemas import BalanceSettleRequest

    ensure_not_support_view(current_user)
    req = BalanceSettleRequest.model_validate(payload or {})
    return await settle_booking_balance(
        get_user_tenant_db(current_user),
        booking_id,
        actor_id=current_user.id,
        note=req.note,
    )


@router.get("/feedback-settings")
async def read_feedback_settings(current_user: ManagerUser) -> dict[str, Any]:
    """Return per-hotel auto-checkout grace hours and feedback settings."""
    from app.checkout_feedback_service import get_feedback_settings

    return await get_feedback_settings(get_user_tenant_db(current_user))


@router.put("/feedback-settings")
async def save_feedback_settings(
    payload: Any,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Update per-hotel auto-checkout grace hours and feedback settings."""
    from app.checkout_feedback_service import update_feedback_settings
    from app.schemas import FeedbackSettingsUpdateRequest

    ensure_not_support_view(current_user)
    req = FeedbackSettingsUpdateRequest.model_validate(payload)
    return await update_feedback_settings(
        get_user_tenant_db(current_user), req.model_dump(), actor_id=current_user.id
    )


@router.get("/feedback")
async def get_manager_feedback_list(
    current_user: ManagerUser,
    rating: int | None = Query(None, ge=1, le=5),
    topic: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
) -> dict[str, Any]:
    """List submitted guest feedback with KPIs and filters."""
    from app.checkout_feedback_service import list_manager_feedback

    return await list_manager_feedback(
        get_user_tenant_db(current_user),
        rating=rating,
        topic=topic,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/feedback/{feedback_id}")
async def read_manager_feedback_detail(
    feedback_id: str,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Return feedback detail and the stay's complete service timeline."""
    from app.checkout_feedback_service import get_manager_feedback_detail

    return await get_manager_feedback_detail(get_user_tenant_db(current_user), feedback_id)


@router.post("/feedback/{feedback_id}/handle")
async def handle_manager_feedback(
    feedback_id: str,
    payload: Any,
    current_user: ManagerUser,
) -> dict[str, Any]:
    """Mark a feedback item as handled with an internal note."""
    from app.checkout_feedback_service import mark_feedback_handled
    from app.schemas import FeedbackHandleRequest

    ensure_not_support_view(current_user)
    req = FeedbackHandleRequest.model_validate(payload or {})
    return await mark_feedback_handled(
        get_user_tenant_db(current_user),
        feedback_id,
        internal_note=req.internal_note,
        actor_id=current_user.id,
    )


@router.post("/feedback/{feedback_id}/reveal")
async def reveal_manager_feedback_contact(
    feedback_id: str,
    current_user: ManagerUser,
) -> dict[str, str]:
    """Audited reveal of guest email and phone on a feedback item."""
    from app.checkout_feedback_service import reveal_feedback_contact

    return await reveal_feedback_contact(
        get_user_tenant_db(current_user),
        feedback_id,
        actor_id=current_user.id,
    )
