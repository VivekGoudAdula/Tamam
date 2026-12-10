"""Public webhook endpoints (signature-verified over raw request body)."""

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from app.db import db_manager
from app.payment_service import handle_cashfree_webhook

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/cashfree")
async def cashfree_webhook(request: Request) -> dict[str, str]:
    """Verify Cashfree webhook signature over raw body and reconcile payment."""
    raw_body = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    try:
        payload: dict[str, Any] = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload"
        ) from exc

    raw_db = db_manager.get_database()
    return await handle_cashfree_webhook(raw_db, raw_body, headers, payload)
