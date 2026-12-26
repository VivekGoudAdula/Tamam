"""Provider client for Bolna Voice AI API (/user/me, /call, /executions/{id})."""

import asyncio
from typing import Any

import httpx

from app.config import get_settings


class BolnaClientError(Exception):
    """Raised when Bolna API fails or key is missing."""


async def _bolna_request(
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Perform an authenticated Bolna API request with timeout and one retry on 5xx/429."""
    settings = get_settings()
    api_key = settings.bolna_api_key.strip()
    if not api_key:
        raise BolnaClientError("BOLNA_API_KEY is not configured.")

    base = settings.bolna_api_base.strip().rstrip("/") or "https://api.bolna.ai"
    url = f"{base}{path}"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    last_err: str = "Unknown Bolna error"
    async with httpx.AsyncClient(timeout=12.0) as client:
        for attempt in range(2):
            try:
                resp = await client.request(method, url, headers=headers, json=json_body)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                    await asyncio.sleep(1.0)
                    continue
                if resp.status_code >= 400:
                    detail = ""
                    try:
                        err_json = resp.json()
                        if isinstance(err_json, dict):
                            detail = str(
                                err_json.get("message")
                                or err_json.get("detail")
                                or err_json.get("error")
                                or ""
                            )
                    except Exception:
                        detail = resp.text[:200]
                    detail = detail.strip()[:200]
                    raise BolnaClientError(
                        f"Bolna HTTP {resp.status_code}" + (f": {detail}" if detail else "")
                    )
                data = resp.json()
                return data if isinstance(data, dict) else {"data": data}
            except httpx.HTTPError as exc:
                last_err = f"Bolna network error: {type(exc).__name__}"
                if attempt == 0:
                    await asyncio.sleep(1.0)
                    continue
                raise BolnaClientError(last_err) from exc
    raise BolnaClientError(last_err)


async def get_account() -> dict[str, Any]:
    """Call GET /user/me to check connection, wallet balance, and concurrency."""
    settings = get_settings()
    if not settings.bolna_api_key.strip():
        return {
            "connected": False,
            "error": "Voice service not configured",
            "wallet": None,
            "concurrency": None,
        }
    try:
        data = await _bolna_request("GET", "/user/me")
        return {
            "connected": True,
            "name": data.get("name"),
            "email": data.get("email"),
            "wallet": data.get("wallet"),
            "concurrency": data.get("concurrency"),
            "error": None,
        }
    except BolnaClientError as exc:
        return {"connected": False, "error": str(exc), "wallet": None, "concurrency": None}


async def place_call(
    *,
    agent_id: str,
    recipient_phone_number: str,
    from_phone_number: str | None = None,
    user_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Initiate an outbound call via POST /call."""
    body: dict[str, Any] = {
        "agent_id": agent_id,
        "recipient_phone_number": recipient_phone_number,
    }
    if from_phone_number:
        body["from_phone_number"] = from_phone_number
    if user_data:
        body["user_data"] = user_data
    return await _bolna_request("POST", "/call", json_body=body)


async def get_execution(execution_id: str) -> dict[str, Any]:
    """Fetch call execution details via GET /executions/{id}."""
    return await _bolna_request("GET", f"/executions/{execution_id}")
