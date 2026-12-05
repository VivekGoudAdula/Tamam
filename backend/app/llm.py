"""Provider-neutral async chat completion adapter (Groq OpenAI-compatible)."""

import asyncio
from contextvars import ContextVar
from typing import Any

import httpx

from app.config import get_settings

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
REQUEST_TIMEOUT_SECONDS = 25.0
MAX_RETRIES = 2

eval_failure_mode: ContextVar[str | None] = ContextVar("eval_failure_mode", default=None)


class LLMError(RuntimeError):
    """Raised when the LLM provider fails or returns an invalid response."""


async def chat_completion(
    *,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.1,
) -> dict[str, Any]:
    """Call an OpenAI-compatible chat completions endpoint with retries and timeout."""
    if eval_failure_mode.get() == "llm_down":
        raise LLMError("Injected LLM outage for evaluation")

    settings = get_settings()
    if not settings.groq_api_key.strip():
        raise LLMError("GROQ_API_KEY is not configured")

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

    last_error: str = "Unknown LLM error"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = await client.post(GROQ_CHAT_URL, json=payload, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"Transport error: {exc}"
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise LLMError(last_error) from exc

            if response.status_code in RETRYABLE_STATUS_CODES:
                last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise LLMError(last_error)

            if response.status_code >= 400:
                raise LLMError(f"HTTP {response.status_code}: {response.text[:200]}")

            try:
                data = response.json()
                choice = data["choices"][0]["message"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMError("Malformed response from LLM provider") from exc

            return choice

    raise LLMError(last_error)
