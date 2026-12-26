"""Provider-neutral async chat completion adapter (Groq OpenAI-compatible)."""

import asyncio
from contextvars import ContextVar
from typing import Any

import httpx

from app.config import get_settings
from app.db import db_manager
from app.platform import record_usage
from app.tenant import current_hotel_id

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
REQUEST_TIMEOUT_SECONDS = 25.0
MAX_RETRIES = 2

eval_failure_mode: ContextVar[str | None] = ContextVar("eval_failure_mode", default=None)


class LLMError(RuntimeError):
    """Raised when the LLM provider fails or returns an invalid response."""

    def __init__(self, message: str, *, error_type: str = "unknown") -> None:
        super().__init__(message)
        self.error_type = error_type


eval_llm_call_count: ContextVar[int] = ContextVar("eval_llm_call_count", default=0)


async def chat_completion(
    *,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.1,
) -> dict[str, Any]:
    """Call an OpenAI-compatible chat completions endpoint with retries and timeout."""
    call_idx = eval_llm_call_count.get() + 1
    eval_llm_call_count.set(call_idx)
    mode = eval_failure_mode.get()
    if mode == "llm_down":
        raise LLMError("Injected LLM outage for evaluation", error_type="eval_injected")
    if mode == "llm_down_after_tool" and call_idx >= 2:
        raise LLMError("Injected LLM outage after tool call", error_type="eval_injected_after_tool")

    settings = get_settings()
    if not settings.groq_api_key.strip():
        raise LLMError("GROQ_API_KEY is not configured", error_type="config")

    clamped_temp = min(max(temperature, 0.0), 0.2)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": clamped_temp,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
        payload["parallel_tool_calls"] = False

    headers = {
        "Authorization": f"Bearer {settings.groq_api_key.strip()}",
        "Content-Type": "application/json",
    }

    last_error = "Unknown LLM error"
    last_type = "unknown"
    tool_retried = False
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = await client.post(GROQ_CHAT_URL, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                last_error = f"Timeout: {exc}"
                last_type = "timeout"
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(0.8 * (2**attempt))
                    continue
                raise LLMError(last_error, error_type=last_type) from exc
            except httpx.TransportError as exc:
                last_error = f"Transport error: {exc}"
                last_type = "transport"
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(0.8 * (2**attempt))
                    continue
                raise LLMError(last_error, error_type=last_type) from exc

            if response.status_code in RETRYABLE_STATUS_CODES:
                last_type = (
                    "rate_limit_429"
                    if response.status_code == 429
                    else f"provider_{response.status_code}"
                )
                last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(0.8 * (2**attempt))
                    continue
                raise LLMError(last_error, error_type=last_type)

            if response.status_code >= 400:
                body_txt = response.text[:300]
                is_tool_err = "tool_use_failed" in body_txt or "tool call" in body_txt.lower()
                if is_tool_err and not tool_retried:
                    tool_retried = True
                    await asyncio.sleep(0.5)
                    continue
                raise LLMError(
                    f"HTTP {response.status_code}: {body_txt[:200]}",
                    error_type="tool_use_failed" if is_tool_err else f"http_{response.status_code}",
                )

            try:
                data = response.json()
                choice = data["choices"][0]["message"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMError(
                    "Malformed response from LLM provider", error_type="malformed_response"
                ) from exc

            usage = data.get("usage") or {}
            try:
                await record_usage(
                    db_manager.get_database(),
                    current_hotel_id.get(),
                    prompt_tokens=int(usage.get("prompt_tokens") or 0),
                    completion_tokens=int(usage.get("completion_tokens") or 0),
                    total_tokens=int(usage.get("total_tokens") or 0),
                )
            except Exception:
                pass

            return choice

    raise LLMError(last_error)
