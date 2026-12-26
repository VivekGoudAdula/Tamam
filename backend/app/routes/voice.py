"""Bolna voice gateway routes: token-scoped /voice/turn/{voice_token} and
/voice/events/{voice_token}.
"""

import asyncio
import hmac
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, status

from app.config import get_settings
from app.db import db_manager
from app.schemas import VoiceEventRequest, VoiceTurnRequest, VoiceTurnResponse
from app.voice_service import (
    handle_bolna_event,
    handle_voice_event,
    handle_voice_turn,
    resolve_hotel_from_voice_token,
)

router = APIRouter(prefix="/voice", tags=["voice"])


def _client_ip(request: Request) -> str:
    """Resolve proxy-aware client IP (X-Forwarded-For first hop, else request.client.host)."""
    xff = request.headers.get("x-forwarded-for") or ""
    if xff.strip():
        return xff.split(",")[0].strip()
    return request.client.host if request.client else ""


def _verify_bolna_ip(request: Request) -> None:
    """Enforce BOLNA_ALLOWED_IPS when BOLNA_ENFORCE_IP is true."""
    cfg = get_settings()
    if not cfg.bolna_enforce_ip:
        return
    allowed = {ip.strip() for ip in cfg.bolna_allowed_ips.split(",") if ip.strip()}
    if not allowed:
        return
    ip = _client_ip(request)
    if ip not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Source IP not allowed")


def _verify_bolna_secret(x_bolna_secret: str | None, authorization: str | None) -> None:
    """Verify the Bolna shared secret header using constant-time comparison."""
    expected = get_settings().bolna_webhook_secret.strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice webhook secret not configured",
        )
    provided = (x_bolna_secret or "").strip()
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid voice secret")


@router.post("/turn/{voice_token}", response_model=VoiceTurnResponse)
async def voice_turn_by_token(
    voice_token: str,
    request: Request,
    payload: dict[str, Any],
) -> VoiceTurnResponse:
    """Bolna custom-function target resolved by path voice_token."""
    _verify_bolna_ip(request)
    raw_db = db_manager.get_database()
    hotel_doc, tdb, voice_settings = await resolve_hotel_from_voice_token(raw_db, voice_token)
    if not get_settings().voice_enabled or not get_settings().bolna_api_key.strip():
        return VoiceTurnResponse(
            speak=(
                "Voice assistance is currently unavailable. Please contact the front desk "
                "or use our online chat."
            ),
            end_call=True,
        )

    raw_param = payload.get("param")
    if isinstance(raw_param, str):
        import json as _json

        try:
            raw_param = _json.loads(raw_param)
        except Exception:
            raw_param = payload
    params = raw_param if isinstance(raw_param, dict) else payload
    exec_id = str(
        params.get("execution_id")
        or params.get("call_id")
        or payload.get("execution_id")
        or payload.get("call_id")
        or "call"
    ).strip()
    caller_num = str(
        params.get("caller_number")
        or params.get("user_number")
        or params.get("from_number")
        or payload.get("caller_number")
        or payload.get("user_number")
        or payload.get("from_number")
        or ""
    ).strip()
    utterance = str(params.get("utterance") or payload.get("utterance") or "").strip()
    language = str(params.get("language") or payload.get("language") or "en").strip()
    cb_token = (
        str(params.get("callback_token") or payload.get("callback_token") or "").strip() or None
    )

    res = await handle_voice_turn(
        raw_db,
        call_id=exec_id,
        caller_number=caller_num,
        dialed_number=voice_settings.get("dialed_number") or "",
        utterance=utterance,
        language=language,
        callback_token=cb_token,
        hotel_override=(hotel_doc, tdb, voice_settings),
    )
    return VoiceTurnResponse(**res)


@router.post("/events/{voice_token}")
async def voice_events_by_token(
    voice_token: str,
    request: Request,
    payload: dict[str, Any],
) -> dict[str, str]:
    """Bolna call-event webhook; validates token & IP, returns 200 fast, processes in background."""
    _verify_bolna_ip(request)
    raw_db = db_manager.get_database()
    hotel_doc, tdb, _vs = await resolve_hotel_from_voice_token(raw_db, voice_token)
    asyncio.create_task(handle_bolna_event(raw_db, hotel_doc=hotel_doc, db=tdb, payload=payload))
    return {"status": "accepted"}


@router.post("/turn", response_model=VoiceTurnResponse)
async def voice_turn(
    payload: VoiceTurnRequest,
    x_bolna_secret: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> VoiceTurnResponse:
    """Process one spoken turn and return {speak, end_call, transfer}."""
    _verify_bolna_secret(x_bolna_secret, authorization)
    res = await handle_voice_turn(
        db_manager.get_database(),
        call_id=payload.call_id,
        caller_number=payload.caller_number,
        dialed_number=payload.dialed_number,
        utterance=payload.utterance,
        language=payload.language,
    )
    return VoiceTurnResponse(**res)


@router.post("/events")
async def voice_events(
    payload: VoiceEventRequest,
    x_bolna_secret: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    """Receive call started/ended/failed lifecycle webhooks."""
    _verify_bolna_secret(x_bolna_secret, authorization)
    return await handle_voice_event(
        db_manager.get_database(),
        event=payload.event,
        call_id=payload.call_id,
        dialed_number=payload.dialed_number,
        duration_seconds=payload.duration_seconds,
        cost_estimate=payload.cost_estimate,
        error=payload.error,
    )
