"""Deterministic policy layer and approval workflow helpers for Tamam."""

import re
from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.task_service import record_audit_event

RESTRICTED_ACTION_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "late_checkout",
        "late check-out requires manager approval",
        re.compile(r"\blate\s+check[\s-]?out\b|\bcheck[\s-]?out\s+late\b", re.IGNORECASE),
    ),
    (
        "early_checkin",
        "early check-in requires manager approval",
        re.compile(r"\bearly\s+check[\s-]?in\b|\bcheck[\s-]?in\s+early\b", re.IGNORECASE),
    ),
    (
        "room_upgrade_or_change",
        "room upgrade or room change requires manager approval",
        re.compile(
            r"\b(room\s+upgrade|upgrade\s+(my\s+)?room|change\s+(my\s+)?room|move\s+rooms?|switch\s+rooms?|better\s+room)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "refund",
        "refunds require manager approval",
        re.compile(r"\brefunds?\b|\bmoney\s+back\b", re.IGNORECASE),
    ),
    (
        "compensation_or_discount",
        "compensation or discount requires manager approval",
        re.compile(
            r"\b(compensation|compensate|discounts?|waive\s+(the\s+)?(fee|charge)|bill\s+credit)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "complimentary_item",
        "complimentary items require manager approval",
        re.compile(
            r"\b(complimentary|free\s+of\s+charge|on\s+the\s+house|for\s+free)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "billing_change",
        "billing or charge changes require manager approval",
        re.compile(
            r"\b(billing\s+change|adjust\s+(the\s+)?bill|remove\s+(the\s+)?charge|charge\s+dispute|invoice\s+change)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "stay_modification",
        "extending or cancelling a stay requires manager approval",
        re.compile(
            r"\b(extend\s+(my\s+)?stay|stay\s+longer|extra\s+night|cancel\s+(my\s+)?(stay|reservation|booking)|shorten\s+(my\s+)?stay)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "extra_charge_special_item",
        "special items with an extra charge require manager approval",
        re.compile(
            r"\b(extra\s+charge|additional\s+charge|surcharge|paid\s+upgrade|extra\s+bed\s+fee|champagne|cake\s+with\s+charge)\b",
            re.IGNORECASE,
        ),
    ),
]

RESTRICTED_ACTION_TYPES: tuple[str, ...] = tuple(rule[0] for rule in RESTRICTED_ACTION_RULES)


def match_restricted_action(text: str) -> tuple[str, str] | None:
    """Deterministically match text against restricted action rules."""
    if not text:
        return None
    for action_type, rule_desc, pattern in RESTRICTED_ACTION_RULES:
        if pattern.search(text):
            return action_type, rule_desc
    return None


async def is_action_approval_required(db: Any, action_type: str) -> bool:
    """Check hotel approval_rules toggles; defaults to True if not explicitly disabled."""
    doc = await db["settings"].find_one({"key": "approval_rules"})
    if doc and isinstance(doc.get("rules"), dict) and action_type in doc["rules"]:
        return bool(doc["rules"][action_type])
    return True


def get_rule_for_action_type(action_type: str) -> str:
    """Return the human-readable rule description for a restricted action_type."""
    for rule_action, rule_desc, _ in RESTRICTED_ACTION_RULES:
        if rule_action == action_type:
            return rule_desc
    return f"restricted action '{action_type}' requires manager approval"


def serialize_approval(doc: dict[str, Any]) -> dict[str, Any]:
    """Convert an approvals MongoDB document into a JSON-serializable dict."""
    return {
        "id": str(doc["_id"]),
        "guest_id": doc["guest_id"],
        "guest_name": doc["guest_name"],
        "room": doc["room"],
        "tier": doc.get("tier", "none"),
        "action_type": doc["action_type"],
        "summary": doc["summary"],
        "triggering_rule": doc["triggering_rule"],
        "details": doc.get("details"),
        "proposed_by": doc.get("proposed_by", "agent"),
        "status": doc["status"],
        "decision_note": doc.get("decision_note"),
        "decided_by": doc.get("decided_by"),
        "decided_at": doc["decided_at"].isoformat() if doc.get("decided_at") else None,
        "task_id": doc.get("task_id"),
        "created_at": doc["created_at"].isoformat(),
    }


async def create_approval_record(
    db: AsyncDatabase,
    *,
    guest_id: str,
    guest_name: str,
    room: str,
    tier: str,
    action_type: str,
    summary: str,
    triggering_rule: str,
    details: dict[str, Any] | None = None,
    proposed_by: str = "agent",
) -> dict[str, Any]:
    """Insert a pending approval record and append an approval.requested audit event."""
    now = datetime.now(UTC)
    doc: dict[str, Any] = {
        "guest_id": guest_id,
        "guest_name": guest_name,
        "room": room,
        "tier": tier,
        "action_type": action_type,
        "summary": summary.strip(),
        "triggering_rule": triggering_rule,
        "details": details,
        "proposed_by": proposed_by,
        "status": "pending",
        "decision_note": None,
        "decided_by": None,
        "decided_at": None,
        "task_id": None,
        "created_at": now,
    }
    result = await db["approvals"].insert_one(doc)
    doc["_id"] = result.inserted_id
    approval_id = str(result.inserted_id)

    await record_audit_event(
        db,
        actor_id="tamam-agent-v1",
        actor_role="agent",
        actor_type="agent",
        action="approval.requested",
        task_id=approval_id,
        status_before=None,
        status_after="pending",
        note=f"{action_type}: {summary.strip()}",
    )
    return serialize_approval(doc)


def format_approval_chat_message(
    *,
    approved: bool,
    summary: str,
    note_or_reason: str | None,
    reply_language: str,
) -> str:
    """Format the manager decision follow-up message in the guest's reply_language."""
    detail = f" ({note_or_reason.strip()})" if note_or_reason and note_or_reason.strip() else ""
    if approved:
        templates = {
            ("en"): (
                "Good news: your request ("
                f"{summary}"
                ") has been approved by the manager"
                f"{detail}"
                ". Our team is handling it now."
            ),
            ("ar"): (
                "خبر سار: تمت الموافقة من المدير على طلبك ("
                f"{summary}"
                ")"
                f"{detail}"
                ". فريقنا يتعامل معه الآن."
            ),
            ("hi"): (
                "अच्छी खबर: मैनेजर ने आपके अनुरोध ("
                f"{summary}"
                ") को स्वीकृत कर दिया है"
                f"{detail}"
                "। हमारी टीम इस पर काम कर रही है।"
            ),
            ("ru"): (
                "Хорошая новость: менеджер одобрил ваш запрос ("
                f"{summary}"
                ")"
                f"{detail}"
                ". Наша команда уже занимается им."
            ),
        }
    else:
        templates = {
            ("en"): (
                f"Update from the manager: your request ({summary}) could not be approved{detail}."
            ),
            "ar": f"تحديث من المدير: تعذر قبول طلبك ({summary}){detail}.",
            "hi": f"मैनेजर की ओर से अपडेट: आपका अनुरोध ({summary}) स्वीकृत नहीं हो सका{detail}।",
            "ru": f"Ответ менеджера: ваш запрос ({summary}) не может быть одобрен{detail}.",
        }
    return templates.get(reply_language, templates["en"])
