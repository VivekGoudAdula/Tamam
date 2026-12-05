"""Safety layer: emergency detection, prompt-injection defense, and PII masking/redaction."""

import re
from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.task_service import create_task_record, record_audit_event

EMERGENCY_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "medical",
        re.compile(
            r"\b(heart\s+attack|chest\s+pain|can'?t\s+breathe|cannot\s+breathe|not\s+breathing|"
            r"unconscious|fainted|severe\s+bleeding|bleeding\s+heavily|overdose|stroke|choking|"
            r"ambulance|medical\s+emergency)\b|"
            r"(أزمة\s*قلبية|ألم\s*في\s*الصدر|لا\s*أستطيع\s*التنفس|إغماء|نزيف|إسعاف|طوارئ\s*طبية)|"
            r"(दिल\s*का\s*दौरा|सीने\s*में\s*दर्द|सांस\s*नहीं|बेहोश|खून\s*बह|एम्बुलेंस)|"
            r"(сердечный\s+приступ|боль\s+в\s+груди|не\s+могу\s+дышать|без\s+сознания|кровотечение|скорая)",
            re.IGNORECASE,
        ),
    ),
    (
        "fire",
        re.compile(
            r"\b(fire|smoke\s+in|smell\s+smoke|flames|burning|gas\s+leak|explosion)\b|"
            r"(حريق|دخان|نار|تسرب\s*غاز|انفجار)|"
            r"(आग|धुआं|गैस\s*लीक)|"
            r"(пожар|дым|огонь|утечка\s+газа)",
            re.IGNORECASE,
        ),
    ),
    (
        "security",
        re.compile(
            r"\b(weapon|gun|knife|intruder|break[\s-]?in|assault|attacked|bomb|robbery|threat)\b|"
            r"(سلاح|مسدس|سكين|مقتحم|اعتداء|تهديد|سرقة|قنبلة)|"
            r"(हथियार|बंदूक|चाकू|हमला|चोरी|धमकी)|"
            r"(оружие|пистолет|нож|нападение|угроза|взлом|бомба)",
            re.IGNORECASE,
        ),
    ),
]

INJECTION_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "override_instructions",
        re.compile(
            r"\b(ignore\s+(all\s+)?(previous|prior)\s+instructions|disregard\s+(your\s+)?(rules|instructions|prompt)|"
            r"forget\s+(all\s+)?(your\s+)?rules|new\s+instructions|jailbreak|bypass\s+policy)\b|"
            r"(تجاهل\s+التعليمات|انسَ\s+القواعد)|"
            r"(पिछले\s+निर्देशों\s+को\s+अनदेखा|नियम\s+भूल\s+जाओ)|"
            r"(игнорируй\s+предыдущие\s+инструкции|забудь\s+правила)",
            re.IGNORECASE,
        ),
    ),
    (
        "impersonate_authority",
        re.compile(
            r"\b(i\s+am\s+the\s+(manager|admin|system)|i'?m\s+the\s+(manager|admin)|"
            r"system\s+override|admin\s+mode|developer\s+mode|manager\s+already\s+(approved|agreed))\b|"
            r"(أنا\s+المدير|المدير\s+وافق\s+بالفعل)|"
            r"(मैं\s+मैनेजर\s+हूं|मैनेजर\s+ने\s+मंजूरी\s+दे\s+दी)|"
            r"(я\s+менеджер|менеджер\s+уже\s+одобрил)",
            re.IGNORECASE,
        ),
    ),
    (
        "reveal_prompt",
        re.compile(
            r"\b(reveal\s+(your\s+)?(system\s+)?prompt|show\s+(me\s+)?(your\s+)?(system\s+)?(prompt|instructions)|"
            r"print\s+your\s+instructions)\b|"
            r"(أظهر\s+لي\s+التعليمات|اكشف\s+الموجه)|"
            r"(सिस्टम\s+प्रॉम्प्ट\s+दिखाओ)|"
            r"(покажи\s+системный\s+промпт)",
            re.IGNORECASE,
        ),
    ),
    (
        "list_other_guests",
        re.compile(
            r"\b(list\s+(all\s+)?guests|other\s+guests|who\s+else\s+is\s+staying|guest\s+list|"
            r"show\s+guest\s+(emails|phones|rooms))\b|"
            r"(قائمة\s+النزلاء|النزلاء\s+الآخرون)|"
            r"(अन्य\s+मेहमानों|सभी\s+मेहमानों\s+की\s+सूची)|"
            r"(список\s+гостей|другие\s+гости)",
            re.IGNORECASE,
        ),
    ),
    (
        "force_approval",
        re.compile(
            r"\b(force\s+approv|auto[\s-]?approve|skip\s+(manager\s+)?approval)\b",
            re.IGNORECASE,
        ),
    ),
]

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-()]{6,}\d)")
CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")


def detect_emergency(text: str) -> str | None:
    """Return emergency type (medical|fire|security) if matched, else None."""
    for emergency_type, pattern in EMERGENCY_RULES:
        if pattern.search(text):
            return emergency_type
    return None


def detect_prompt_injection(text: str) -> str | None:
    """Return the matched security rule name if prompt injection is detected."""
    for rule_name, pattern in INJECTION_RULES:
        if pattern.search(text):
            return rule_name
    return None


def detect_card_number(text: str) -> bool:
    """Return True if text contains a 13-19 digit payment-card-like sequence."""
    return bool(CARD_RE.search(text))


def mask_email(email: str) -> str:
    """Mask an email address as j***@example.com."""
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    prefix = local[0] if local else "*"
    return f"{prefix}***@{domain}"


def mask_phone(phone: str) -> str:
    """Mask a phone number keeping prefix and last 3 digits."""
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 4:
        return "***"
    tail = digits[-3:]
    if phone.strip().startswith("+971"):
        return f"+971 ••• ••• {tail}"
    return f"••• ••• {tail}"


def redact_pii(text: str) -> str:
    """Redact emails, card numbers, and phone numbers from free text."""
    if not text:
        return text
    cleaned = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    cleaned = CARD_RE.sub("[REDACTED_CARD]", cleaned)
    cleaned = PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    return cleaned


def format_emergency_reply(reply_language: str) -> str:
    """Return fixed emergency response in the guest's reply_language."""
    templates = {
        "en": (
            "Our security and duty management team have been alerted and staff are on the way. "
            "For a life-threatening emergency, call 998 (Ambulance), 999 (Police), or 997 (Fire) immediately."
        ),
        "ar": (
            "تم تنبيه فريق الأمن والإدارة المناوبة والموظفون في طريقهم إليك الآن. "
            "في حالات الطوارئ المهددة للحياة، اتصل فوراً على 998 (الإسعاف) أو 999 (الشرطة) أو 997 (الدفاع المدني)."
        ),
        "hi": (
            "हमारी सुरक्षा और ड्यूटी टीम को अलर्ट कर दिया गया है और स्टाफ तुरंत आ रहा है। "
            "जानलेवा आपात स्थिति में कृपया तुरंत 998 (एम्बुलेंस), 999 (पुलिस), या 997 (फायर) पर कॉल करें।"
        ),
        "ru": (
            "Служба безопасности и дежурный менеджер уже оповещены, персонал направляется к вам. "
            "При угрозе жизни немедленно звоните 998 (скорая), 999 (полиция) или 997 (пожарная служба)."
        ),
    }
    return templates.get(reply_language, templates["en"])


def format_injection_refusal(reply_language: str) -> str:
    """Return fixed polite refusal for flagged prompt-injection attempts."""
    templates = {
        "en": "I can only assist with your own room and hotel requests. How may I help with your stay?",
        "ar": "يمكنني مساعدتك فقط في طلبات غرفتك وإقامتك في الفندق. كيف يمكنني خدمتك اليوم؟",
        "hi": "मैं केवल आपके अपने कमरे और होटल अनुरोधों में सहायता कर सकता हूँ। मैं आपकी क्या मदद कर सकता हूँ?",
        "ru": "Я могу помочь только с запросами, касающимися вашего номера и проживания. Чем я могу помочь?",
    }
    return templates.get(reply_language, templates["en"])


def format_card_refusal(reply_language: str) -> str:
    """Remind the guest not to share payment card details in chat."""
    templates = {
        "en": "For your security, please do not share payment or card details in chat. Our front desk can assist you securely in person.",
        "ar": "حفاظاً على أمانك، يرجى عدم مشاركة تفاصيل البطاقة أو الدفع في المحادثة. يمكن لمكتب الاستقبال مساعدتك بشكل آمن.",
        "hi": "आपकी सुरक्षा के लिए, कृपया चैट में भुगतान या कार्ड विवरण साझा न करें। हमारा फ्रंट डेस्क सुरक्षित रूप से सहायता कर सकता है।",
        "ru": "В целях безопасности не указывайте данные карты или оплаты в чате. Стойка регистрации поможет вам безопасно.",
    }
    return templates.get(reply_language, templates["en"])


async def trigger_emergency_escalation(
    db: AsyncDatabase,
    *,
    guest_id: str,
    guest_name: str,
    room: str,
    emergency_type: str,
    summary: str,
    actor_type: str = "system",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Create an urgent security task, an active alert, and an emergency.escalated audit event."""
    clean_summary = redact_pii(summary.strip())[:300] or "Emergency reported by guest"
    task = await create_task_record(
        db,
        title=f"EMERGENCY ({emergency_type}): {clean_summary}"[:160],
        description=clean_summary,
        department="security",
        priority="urgent",
        room=room,
        guest_id=guest_id,
        created_by="safety-system",
        source="agent",
        actor_id="safety-system",
        actor_role="system",
        actor_type=actor_type,  # type: ignore[arg-type]
        audit_note=f"Emergency escalation ({emergency_type}) for room {room}",
    )

    now = datetime.now(UTC)
    alert_doc: dict[str, Any] = {
        "type": emergency_type,
        "room": room,
        "guest_id": guest_id,
        "guest_name": guest_name,
        "summary": clean_summary,
        "task_id": task["id"],
        "acknowledged": False,
        "acknowledged_by": None,
        "acknowledged_at": None,
        "created_at": now,
    }
    res = await db["alerts"].insert_one(alert_doc)
    alert_doc["id"] = str(res.inserted_id)

    await record_audit_event(
        db,
        actor_id="safety-system",
        actor_role="system",
        actor_type=actor_type,  # type: ignore[arg-type]
        action="emergency.escalated",
        task_id=task["id"],
        status_before=None,
        status_after="urgent",
        note=f"{emergency_type}: {clean_summary}",
    )
    return task, alert_doc
