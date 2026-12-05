"""Staff-language task instruction and completion-note translation using MODEL_FAST."""

import re
from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings
from app.llm import chat_completion

STAFF_LANGUAGE_NAMES: dict[str, str] = {
    "ar": "Arabic",
    "en": "English",
    "hi": "Hindi",
    "ur": "Urdu",
    "tl": "Tagalog",
    "ml": "Malayalam",
}

NUMBER_RE = re.compile(r"\d+")


def _numbers_preserved(source: str, target: str) -> bool:
    """Verify every numeric token in source appears in target."""
    source_nums = NUMBER_RE.findall(source)
    return all(num in target for num in source_nums)


def _build_english_instruction(task_doc: dict[str, Any]) -> str:
    """Combine task title and description into a clean English instruction string."""
    title = str(task_doc.get("title") or "").strip()
    desc = str(task_doc.get("description") or "").strip()
    if desc and desc != title:
        return f"{title}\n{desc}"
    return title


async def translate_task_instruction(
    db: AsyncDatabase,
    task_doc: dict[str, Any],
    staff_doc: dict[str, Any],
) -> dict[str, Any]:
    """Translate task title+description into staff's primary language, caching per (task, lang)."""
    en_text = _build_english_instruction(task_doc)
    languages = staff_doc.get("languages") or ["en"]
    target_lang = str(languages[0]) if languages else "en"

    if target_lang == "en" or target_lang not in STAFF_LANGUAGE_NAMES:
        return {
            "en": en_text,
            "local": en_text,
            "language": "en",
            "auto_translated": False,
            "translation_unavailable": False,
        }

    task_id = str(task_doc["_id"])
    cached = await db["translations"].find_one(
        {"task_id": task_id, "target": target_lang, "source": en_text, "ok": True}
    )
    if cached and cached.get("result"):
        return {
            "en": en_text,
            "local": str(cached["result"]),
            "language": target_lang,
            "auto_translated": True,
            "translation_unavailable": False,
        }

    settings = get_settings()
    model = settings.model_fast
    lang_name = STAFF_LANGUAGE_NAMES[target_lang]
    system_msg = (
        f"Translate the hotel staff task instruction from English into {lang_name}. "
        "Translate ONLY the words. Keep all room numbers, quantities, times, and proper names "
        "exactly as written in the source. Return only the translated text with no commentary."
    )

    translated = ""
    ok = False
    try:
        resp = await chat_completion(
            model=model,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": en_text},
            ],
            temperature=0.1,
        )
        candidate = str(resp.get("content") or "").strip()
        if candidate and _numbers_preserved(en_text, candidate):
            translated = candidate
            ok = True
    except Exception:
        ok = False

    await db["translations"].insert_one(
        {
            "task_id": task_id,
            "source": en_text,
            "target": target_lang,
            "result": translated if ok else en_text,
            "model": model,
            "ok": ok,
            "rating": None,
            "created_at": datetime.now(UTC),
        }
    )

    if not ok:
        return {
            "en": en_text,
            "local": en_text,
            "language": target_lang,
            "auto_translated": False,
            "translation_unavailable": True,
        }

    return {
        "en": en_text,
        "local": translated,
        "language": target_lang,
        "auto_translated": True,
        "translation_unavailable": False,
    }


async def translate_staff_note_to_en(
    db: AsyncDatabase,
    *,
    task_id: str,
    note: str | None,
    source_lang: str,
) -> str | None:
    """Translate a staff completion note into English, preserving numbers."""
    if not note or not note.strip():
        return None
    clean_note = note.strip()
    if source_lang == "en":
        return clean_note

    settings = get_settings()
    model = settings.model_fast
    lang_name = STAFF_LANGUAGE_NAMES.get(source_lang, "the staff member's language")
    system_msg = (
        f"Translate this hotel staff completion note from {lang_name} into English. "
        "Keep all numbers, room numbers, quantities, and names exact. Return only the English text."
    )

    translated = clean_note
    ok = False
    try:
        resp = await chat_completion(
            model=model,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": clean_note},
            ],
            temperature=0.1,
        )
        candidate = str(resp.get("content") or "").strip()
        if candidate and _numbers_preserved(clean_note, candidate):
            translated = candidate
            ok = True
    except Exception:
        ok = False

    await db["translations"].insert_one(
        {
            "task_id": task_id,
            "source": clean_note,
            "target": "en",
            "result": translated if ok else clean_note,
            "model": model,
            "ok": ok,
            "rating": None,
            "created_at": datetime.now(UTC),
        }
    )
    return translated
