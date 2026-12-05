"""Meta WhatsApp Cloud API client, signature verification, and guest linking/webhook logic."""

import hashlib
import hmac
import logging
import re
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.agent import run_guest_agent
from app.config import get_settings
from app.safety import redact_pii
from app.task_service import (
    confirm_guest_task,
    format_reopened_reply,
    get_guest_reply_language_by_id,
    report_guest_issue,
)

logger = logging.getLogger(__name__)

LINK_CMD_RE = re.compile(r"^LINK\s+([A-Za-z0-9]{6})$", re.IGNORECASE)
RATE_LIMIT_MAX = 10
RATE_LIMIT_WINDOW_SEC = 60.0
_rate_buckets: dict[str, list[float]] = defaultdict(list)


def verify_whatsapp_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Verify Meta X-Hub-Signature-256 header using WHATSAPP_APP_SECRET."""
    settings = get_settings()
    secret = settings.whatsapp_app_secret.strip()
    if not secret or not signature_header:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={expected}", signature_header.strip())


def _is_rate_limited(phone_number: str) -> bool:
    """Simple per-number sliding window rate limiter."""
    now = time.monotonic()
    timestamps = [t for t in _rate_buckets[phone_number] if now - t < RATE_LIMIT_WINDOW_SEC]
    if len(timestamps) >= RATE_LIMIT_MAX:
        _rate_buckets[phone_number] = timestamps
        return True
    timestamps.append(now)
    _rate_buckets[phone_number] = timestamps
    return False


async def _post_graph_message(payload: dict[str, Any]) -> None:
    """Send a message via Meta Graph API, logging failures without exposing tokens."""
    settings = get_settings()
    token = settings.whatsapp_token.strip()
    phone_id = settings.whatsapp_phone_number_id.strip()
    if not token or not phone_id:
        return

    version = settings.whatsapp_api_version.strip() or "v21.0"
    url = f"https://graph.facebook.com/{version}/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code >= 400:
                logger.warning("WhatsApp send failed with HTTP %s", resp.status_code)
    except Exception as exc:
        logger.warning("WhatsApp send error: %s", type(exc).__name__)


async def send_whatsapp_text(to_number: str, text: str) -> None:
    """Send a plain text message to a WhatsApp user."""
    await _post_graph_message(
        {
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "text",
            "text": {"body": text[:4096]},
        }
    )


async def send_whatsapp_confirmation_buttons(
    to_number: str,
    task_id: str,
    text: str,
) -> None:
    """Send interactive Yes, resolved / Not resolved reply buttons for task confirmation."""
    await _post_graph_message(
        {
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": text[:1024]},
                "action": {
                    "buttons": [
                        {
                            "type": "reply",
                            "reply": {"id": f"confirm:{task_id}", "title": "Yes, resolved"},
                        },
                        {
                            "type": "reply",
                            "reply": {"id": f"report:{task_id}", "title": "Not resolved"},
                        },
                    ]
                },
            },
        }
    )


async def notify_guest_whatsapp_if_linked(
    db: AsyncDatabase,
    guest_id: str | None,
    text: str,
    *,
    confirmation_task_id: str | None = None,
) -> None:
    """Send an update to the guest's linked WhatsApp number if configured."""
    if not guest_id:
        return
    try:
        user_doc = await db["users"].find_one({"_id": ObjectId(guest_id)}, {"whatsapp_number": 1})
    except Exception:
        return
    wa_number = user_doc.get("whatsapp_number") if user_doc else None
    if not wa_number:
        return

    if confirmation_task_id:
        await send_whatsapp_confirmation_buttons(wa_number, confirmation_task_id, text)
    else:
        await send_whatsapp_text(wa_number, text)


async def _handle_link_command(db: AsyncDatabase, from_number: str, code: str) -> None:
    """Validate a one-time link code and bind the WhatsApp number to the guest account."""
    now = datetime.now(UTC)
    link_doc = await db["whatsapp_link_codes"].find_one(
        {
            "code": code.upper(),
            "used": False,
            "expires_at": {"$gt": now},
        }
    )
    if link_doc is None:
        await send_whatsapp_text(
            from_number,
            "That link code is invalid or expired. Please generate a new code on the Tamam guest page.",
        )
        return

    await db["whatsapp_link_codes"].update_one(
        {"_id": link_doc["_id"]},
        {"$set": {"used": True, "used_at": now}},
    )
    await db["users"].update_one(
        {"_id": ObjectId(link_doc["guest_id"])},
        {"$set": {"whatsapp_number": from_number}},
    )
    if link_doc.get("email"):
        await db["guests"].update_one(
            {"email": link_doc["email"]},
            {"$set": {"whatsapp_number": from_number}},
        )

    await send_whatsapp_text(
        from_number,
        "Your WhatsApp is now linked to Tamam! You can message us here anytime during your stay.",
    )


async def _handle_button_reply(
    db: AsyncDatabase,
    from_number: str,
    button_id: str,
) -> None:
    """Map interactive confirmation button replies to confirm/report-issue actions."""
    user_doc = await db["users"].find_one({"whatsapp_number": from_number, "role": "guest"})
    if user_doc is None:
        return

    guest_id = str(user_doc["_id"])
    reply_language = await get_guest_reply_language_by_id(db, guest_id)

    if button_id.startswith("confirm:"):
        task_id = button_id.split(":", 1)[1]
        try:
            await confirm_guest_task(db, task_id=task_id, guest_id=guest_id, actor_type="user")
            ack_map = {
                "en": "Thank you for confirming! Glad everything went well.",
                "ar": "شكراً لتأكيدك! يسعدنا أن كل شيء سار على ما يرام.",
                "hi": "पुष्टि करने के लिए धन्यवाद! हमें खुशी है कि सब ठीक रहा।",
                "ru": "Спасибо за подтверждение! Рады, что всё прошло хорошо.",
            }
            reply_text = ack_map.get(reply_language, ack_map["en"])
            await db["chat_messages"].insert_one(
                {
                    "guest_id": guest_id,
                    "role": "assistant",
                    "content": reply_text,
                    "tasks_created": [],
                    "channel": "whatsapp",
                    "created_at": datetime.now(UTC),
                }
            )
            await send_whatsapp_text(from_number, reply_text)
        except Exception:
            await send_whatsapp_text(from_number, "This request is no longer awaiting confirmation.")
    elif button_id.startswith("report:"):
        task_id = button_id.split(":", 1)[1]
        try:
            await report_guest_issue(db, task_id=task_id, guest_id=guest_id, actor_type="user")
            reply_text = format_reopened_reply(reply_language)
            await db["chat_messages"].insert_one(
                {
                    "guest_id": guest_id,
                    "role": "assistant",
                    "content": reply_text,
                    "tasks_created": [],
                    "channel": "whatsapp",
                    "created_at": datetime.now(UTC),
                }
            )
            await send_whatsapp_text(from_number, reply_text)
        except Exception:
            await send_whatsapp_text(from_number, "This request is no longer awaiting confirmation.")


async def process_whatsapp_payload(db: AsyncDatabase, payload: dict[str, Any]) -> None:
    """Process incoming WhatsApp Cloud API webhook events in the background."""
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value") or {}
            for msg in value.get("messages", []):
                msg_id = msg.get("id")
                from_number = str(msg.get("from") or "").strip()
                if not msg_id or not from_number:
                    continue

                # Dedupe by WhatsApp message id.
                try:
                    await db["whatsapp_dedup"].insert_one(
                        {"message_id": msg_id, "created_at": datetime.now(UTC)}
                    )
                except DuplicateKeyError:
                    continue

                if _is_rate_limited(from_number):
                    continue

                msg_type = msg.get("type")
                if msg_type == "interactive":
                    btn = (msg.get("interactive") or {}).get("button_reply") or {}
                    btn_id = str(btn.get("id") or "")
                    if btn_id:
                        await _handle_button_reply(db, from_number, btn_id)
                    continue

                if msg_type != "text":
                    continue

                text = str((msg.get("text") or {}).get("body") or "").strip()
                if not text:
                    continue

                link_match = LINK_CMD_RE.match(text)
                if link_match:
                    await _handle_link_command(db, from_number, link_match.group(1))
                    continue

                user_doc = await db["users"].find_one(
                    {"whatsapp_number": from_number, "role": "guest"}
                )
                if user_doc is None:
                    await send_whatsapp_text(
                        from_number,
                        "Your number is not linked yet. Please log in to the Tamam guest chat page "
                        "and send LINK <code> to connect your stay.",
                    )
                    continue

                guest_id = str(user_doc["_id"])
                reservation = await db["reservations"].find_one(
                    {"guest_email": user_doc["email"], "status": "in_house"}
                )
                if reservation is None:
                    await send_whatsapp_text(
                        from_number,
                        "No active in-house reservation was found for your account.",
                    )
                    continue

                guest_doc = await db["guests"].find_one({"email": user_doc["email"]})
                tier = guest_doc.get("tier", "none") if guest_doc else "none"
                reply_language = await get_guest_reply_language_by_id(db, guest_id)
                first_name = (
                    user_doc["name"].strip().split()[0] if user_doc.get("name", "").strip() else "Guest"
                )
                room = reservation["room_number"]

                history_cursor = (
                    db["chat_messages"]
                    .find({"guest_id": guest_id})
                    .sort("created_at", -1)
                    .limit(6)
                )
                recent_docs = [doc async for doc in history_cursor]
                recent_docs.reverse()
                history = [{"role": d["role"], "content": d["content"]} for d in recent_docs]

                result = await run_guest_agent(
                    db,
                    guest_id=guest_id,
                    guest_name=user_doc["name"],
                    first_name=first_name,
                    room=room,
                    tier=tier,
                    reply_language=reply_language,
                    message=text,
                    history=history,
                )

                now = datetime.now(UTC)
                task_chips = [{"id": t["id"], "title": t["title"]} for t in result["tasks_created"]]
                await db["chat_messages"].insert_many(
                    [
                        {
                            "guest_id": guest_id,
                            "role": "user",
                            "content": redact_pii(text),
                            "tasks_created": [],
                            "channel": "whatsapp",
                            "created_at": now,
                        },
                        {
                            "guest_id": guest_id,
                            "role": "assistant",
                            "content": redact_pii(result["reply"]),
                            "tasks_created": task_chips,
                            "channel": "whatsapp",
                            "created_at": now + timedelta(milliseconds=1),
                        },
                    ]
                )
                await send_whatsapp_text(from_number, result["reply"])
