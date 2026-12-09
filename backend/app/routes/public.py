"""Public (unauthenticated) hotel page, photo serving, lead capture, and concierge routes."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status

from app.concierge_agent import run_public_concierge
from app.db import db_manager
from app.public_service import (
    check_rate_limit,
    create_public_lead,
    get_public_hotel_payload,
    get_public_photo_bytes,
    resolve_published_hotel_by_slug,
)
from app.schemas import PublicConciergeRequest, PublicLeadCreateRequest

router = APIRouter(prefix="/public", tags=["public"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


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
    _, tdb, _ = await resolve_published_hotel_by_slug(raw_db, slug)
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
    return await run_public_concierge(
        raw_db,
        tdb,
        hotel_id=hotel["id"],
        session_id=payload.session_id,
        message=payload.message,
        language=payload.language,
    )
