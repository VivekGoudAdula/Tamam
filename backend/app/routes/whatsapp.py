"""Meta WhatsApp Cloud API webhook verification and event ingestion routes."""

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse

from app.config import get_settings
from app.db import db_manager
from app.whatsapp import process_whatsapp_payload, verify_whatsapp_signature

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.get("/whatsapp")
async def verify_whatsapp_webhook(
    hub_mode: str | None = Query(None, alias="hub.mode"),
    hub_verify_token: str | None = Query(None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(None, alias="hub.challenge"),
) -> PlainTextResponse:
    """Verify the Meta WhatsApp webhook subscription."""
    settings = get_settings()
    expected_token = settings.whatsapp_verify_token.strip()
    if (
        expected_token
        and hub_mode == "subscribe"
        and hub_verify_token == expected_token
        and hub_challenge is not None
    ):
        return PlainTextResponse(content=hub_challenge)

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Webhook verification failed")


@router.post("/whatsapp")
async def receive_whatsapp_webhook(request: Request) -> dict[str, str]:
    """Verify X-Hub-Signature-256, return 200 immediately, and process in background."""
    raw_body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    if not verify_whatsapp_signature(raw_body, signature):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid signature")

    try:
        payload: dict[str, Any] = json.loads(raw_body.decode("utf-8"))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON") from exc

    db = db_manager.get_database()
    asyncio.create_task(process_whatsapp_payload(db, payload))
    return {"status": "ok"}
