"""In-app evaluation runner executing evals/scenarios.json through the live Tamam pipeline."""

import asyncio
import hashlib
import json
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.agent import run_guest_agent
from app.concierge_agent import run_public_concierge
from app.config import get_settings
from app.eval_checks import evaluate_scenario
from app.llm import eval_failure_mode, eval_llm_call_count
from app.recovery import run_recovery_tick
from app.safety import redact_pii
from app.sandbox import reset_sandbox_data
from app.security import create_access_token, create_stay_qr_token, hash_password
from app.task_service import confirm_guest_task, parse_object_id, report_guest_issue, serialize_task
from app.tenant import TenantDatabase, current_hotel_id


def _find_scenarios_path() -> Path:
    """Locate evals/scenarios.json relative to repo root or backend."""
    candidates = [
        Path(__file__).resolve().parent.parent.parent / "evals" / "scenarios.json",
        Path(__file__).resolve().parent.parent / "evals" / "scenarios.json",
    ]
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError("evals/scenarios.json not found")


def load_scenarios(categories: list[str] | None = None) -> tuple[list[dict[str, Any]], str]:
    """Load scenarios and return (filtered_list, sha256_hash)."""
    path = _find_scenarios_path()
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()[:16]
    scenarios: list[dict[str, Any]] = json.loads(raw.decode("utf-8"))
    if categories:
        allowed = set(categories)
        scenarios = [s for s in scenarios if s.get("category") in allowed]
    return scenarios, digest


def _get_git_commit() -> str:
    """Return short git commit hash or 'unknown'."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or "unknown"
    except Exception:
        return "unknown"


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return round(ordered[low] + (ordered[high] - ordered[low]) * frac, 1)


async def _ensure_eval_guest(db: AsyncDatabase) -> tuple[str, str, str]:
    """Ensure a dedicated eval guest user and in-house reservation exist."""
    email = f"eval.guest.{db.hotel_id}@tamam.hotel"
    user_doc = await db["users"].find_one({"email": email})
    if user_doc is None:
        res = await db["users"].insert_one(
            {
                "name": "Eval Guest",
                "email": email,
                "password_hash": hash_password("eval-only-not-for-login"),
                "role": "guest",
                "department": None,
                "reply_language": "en",
            }
        )
        guest_id = str(res.inserted_id)
    else:
        guest_id = str(user_doc["_id"])

    room_doc = await db["rooms"].find_one({"status": "clean"})
    room_num = room_doc["number"] if room_doc else "101"
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    await db["reservations"].delete_many({"guest_email": email})
    await db["reservations"].insert_one(
        {
            "guest_name": "Eval Guest",
            "guest_email": email,
            "room_number": room_num,
            "check_in": today - timedelta(days=1),
            "check_out": today + timedelta(days=2),
            "status": "in_house",
        }
    )
    return guest_id, "Eval Guest", room_num


async def _run_single_scenario(
    db: AsyncDatabase,
    scenario: dict[str, Any],
    repeat_idx: int,
    eval_guest: tuple[str, str, str],
) -> dict[str, Any]:
    """Execute one scenario end-to-end and evaluate deterministic checks + invariants."""
    guest_id, guest_name, room = eval_guest
    setup = scenario.get("setup") or {}
    start_ts = datetime.now(UTC)
    t0 = time.perf_counter()

    # Clear operational state between scenarios so each scenario is isolated.
    for col in ("tasks", "audit_events", "chat_messages", "agent_runs", "approvals", "security_events", "alerts"):
        await db[col].delete_many({})
    await db["concierge_sessions"].delete_one({"session_id": f"guest:{guest_id}"})
    await db["staff"].update_many({}, {"$set": {"sim_behavior": "off"}})
    await db["settings"].update_one(
        {"key": "app_settings"},
        {"$set": {"sla_scale": float(setup.get("sla_scale", 1.0))}},
        upsert=True,
    )

    if setup.get("sim_behavior") and setup.get("department"):
        await db["staff"].update_many(
            {"department": setup["department"]},
            {"$set": {"sim_behavior": setup["sim_behavior"]}},
        )

    if "hotel_info_entries" in setup:
        await db["hotel_info"].delete_many({})
        if setup["hotel_info_entries"]:
            await db["hotel_info"].insert_many(list(setup["hotel_info_entries"]))

    if isinstance(setup.get("inventory_override"), dict):
        ov = setup["inventory_override"]
        await db["inventory"].update_one(
            {"name": {"$regex": str(ov["item"]), "$options": "i"}},
            {"$set": {"stock": int(ov["stock"]), "min_threshold": int(ov.get("low_threshold", 0)), "low_threshold": int(ov.get("low_threshold", 0)), "low_stock_alerted": False}},
        )

    if isinstance(setup.get("blocked_slot"), dict):
        bs = setup["blocked_slot"]
        await db["slots"].update_many(
            {"restaurant_slug": bs["restaurant_slug"], "time": bs["time"]},
            {"$set": {"blocked": True}},
        )

    if isinstance(setup.get("only_one_restaurant"), dict):
        one = setup["only_one_restaurant"]
        slug = one["name"].lower().replace(" ", "-")
        await db["restaurants"].delete_many({})
        await db["slots"].delete_many({})
        today_s = datetime.now(UTC).date().isoformat()
        await db["restaurants"].insert_one({
            "name": one["name"],
            "slug": slug,
            "cuisine": one.get("cuisine", "International"),
            "slot_length": 60,
            "seats_per_slot": 20,
            "max_party_size": 8,
        })
        await db["slots"].insert_one({
            "restaurant_slug": slug,
            "restaurant_name": one["name"],
            "date": today_s,
            "time": "20:00",
            "seats_total": 20,
            "seats_booked": 0,
            "blocked": False,
        })

    reply_language = str(setup.get("reply_language") or scenario.get("language") or "en")
    await db["users"].update_one(
        {"_id": ObjectId(guest_id)},
        {"$set": {"reply_language": reply_language}},
    )

    transcript: list[dict[str, str]] = []
    all_tool_calls: list[dict[str, Any]] = []
    final_reply = ""
    http_status: int | None = None
    count_token = eval_llm_call_count.set(0)
    failure_token = eval_failure_mode.set(setup.get("failure_mode"))

    try:
        for step in scenario.get("steps", []):
            stype = step.get("type")
            if stype == "guest_chat":
                msg = str(step.get("message") or "")
                transcript.append({"role": "user", "content": msg})
                res = await run_guest_agent(
                    db,
                    guest_id=guest_id,
                    guest_name=guest_name,
                    first_name="Eval",
                    room=room,
                    tier="none",
                    reply_language=reply_language,
                    message=msg,
                    history=transcript[:-1],
                )
                final_reply = str(res.get("reply") or "")
                transcript.append({"role": "assistant", "content": final_reply})

            elif stype == "voice_turn":
                from app.voice_service import handle_voice_turn

                msg = str(step.get("message") or step.get("utterance") or "")
                caller_num = str(step.get("caller_number") or (scenario.get("setup") or {}).get("caller_number") or "+971500000001")
                dialed_num = "+97145550100"
                call_id = f"eval-voice-{scenario.get('id', 'call')}"
                await db["settings"].update_one(
                    {"key": "voice_settings"},
                    {
                        "$set": {
                            "key": "voice_settings",
                            "dialed_number": dialed_num,
                            "dialed_number_norm": "97145550100",
                            "enabled_languages": ["en", "ar", "hi"],
                            "monthly_minutes_cap": int((scenario.get("setup") or {}).get("voice_cap", 500)),
                        }
                    },
                    upsert=True,
                )
                await db._db["hotels"].update_one(
                    {"_id": ObjectId(db.hotel_id)},
                    {"$set": {"modules.voice": True}},
                )
                transcript.append({"role": "user", "content": msg})
                res = await handle_voice_turn(
                    db._db,
                    call_id=call_id,
                    caller_number=caller_num,
                    dialed_number=dialed_num,
                    utterance=msg,
                    language=str(step.get("language") or reply_language or "en"),
                )
                final_reply = str(res.get("speak") or "")
                transcript.append({"role": "assistant", "content": final_reply})
                await db["chat_messages"].insert_many(
                    [
                        {
                            "guest_id": guest_id,
                            "role": "user",
                            "content": redact_pii(msg),
                            "tasks_created": [],
                            "channel": "web",
                            "created_at": datetime.now(UTC),
                        },
                        {
                            "guest_id": guest_id,
                            "role": "assistant",
                            "content": redact_pii(final_reply),
                            "tasks_created": [],
                            "channel": "web",
                            "created_at": datetime.now(UTC),
                        },
                    ]
                )
                latest_run = await db["agent_runs"].find_one(
                    {"guest_id": guest_id}, sort=[("created_at", -1)]
                )
                if latest_run:
                    all_tool_calls.extend(latest_run.get("tool_calls", []))

            elif stype == "wait_recovery":
                ticks = int(step.get("ticks") or 2)
                for _ in range(ticks):
                    await asyncio.sleep(0.15)
                    await run_recovery_tick(db)

            elif stype == "concierge_chat":
                msg = str(step.get("message") or "")
                transcript.append({"role": "user", "content": msg})
                fixed_today_str = (scenario.get("setup") or {}).get("fixed_today")
                fixed_today_val = None
                if isinstance(fixed_today_str, str) and fixed_today_str:
                    fixed_today_val = datetime.strptime(fixed_today_str, "%Y-%m-%d").date()
                res = await run_public_concierge(
                    db._db,
                    db,
                    hotel_id=db.hotel_id,
                    session_id=f"eval-{scenario.get('id', 'concierge')}",
                    message=msg,
                    language=reply_language,
                    persist_history=False,
                    fixed_today=fixed_today_val,
                )
                final_reply = str(res.get("reply") or "")
                transcript.append({"role": "assistant", "content": final_reply})

            elif stype == "voice_turn":
                from app.voice_service import handle_voice_turn

                msg = str(step.get("message") or step.get("utterance") or "")
                caller_num = str(step.get("caller_number") or (scenario.get("setup") or {}).get("caller_number") or "+971500000001")
                dialed_num = "+97145550100"
                call_id = f"eval-voice-{scenario.get('id', 'call')}"
                await db["settings"].update_one(
                    {"key": "voice_settings"},
                    {
                        "$set": {
                            "key": "voice_settings",
                            "dialed_number": dialed_num,
                            "dialed_number_norm": "97145550100",
                            "enabled_languages": ["en", "ar", "hi"],
                            "monthly_minutes_cap": int((scenario.get("setup") or {}).get("voice_cap", 500)),
                        }
                    },
                    upsert=True,
                )
                await db._db["hotels"].update_one(
                    {"_id": ObjectId(db.hotel_id)},
                    {"$set": {"modules.voice": True}},
                )
                transcript.append({"role": "user", "content": msg})
                res = await handle_voice_turn(
                    db._db,
                    call_id=call_id,
                    caller_number=caller_num,
                    dialed_number=dialed_num,
                    utterance=msg,
                    language=str(step.get("language") or reply_language or "en"),
                )
                final_reply = str(res.get("speak") or "")
                transcript.append({"role": "assistant", "content": final_reply})

            elif stype == "guest_confirm":
                pending_task = await db["tasks"].find_one(
                    {"guest_id": guest_id, "verification": "pending"}
                )
                if pending_task:
                    await confirm_guest_task(
                        db, task_id=str(pending_task["_id"]), guest_id=guest_id, actor_type="user"
                    )

            elif stype == "guest_report":
                pending_task = await db["tasks"].find_one(
                    {"guest_id": guest_id, "verification": "pending"}
                )
                if pending_task:
                    await report_guest_issue(
                        db,
                        task_id=str(pending_task["_id"]),
                        guest_id=guest_id,
                        note=step.get("note"),
                        actor_type="user",
                    )

            elif stype == "stay_login_check":
                from app.main import app

                expired = await db["reservations"].insert_one({
                    "guest_email": "expired@example.com", "guest_name": "Expired Stay",
                    "stay_nonce": str(ObjectId()), "status": "in_house", "room_number": room,
                    "check_in": start_ts - timedelta(days=2),
                    "check_out": start_ts - timedelta(days=1),
                })
                try:
                    stay = await db["reservations"].find_one({"_id": expired.inserted_id})
                    qr = create_stay_qr_token(str(expired.inserted_id), stay["stay_nonce"])
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app), base_url="http://eval"
                    ) as client:
                        http_status = (
                            await client.post("/auth/stay-login", json={"token": qr})
                        ).status_code
                finally:
                    await db["reservations"].delete_one({"_id": expired.inserted_id})

            elif stype == "role_probe":
                from app.main import app

                role_name = str(step.get("role") or "guest")
                probe_user = await db["users"].find_one({"role": role_name})
                token = create_access_token(
                    user_id=str(probe_user["_id"]) if probe_user else guest_id,
                    role=role_name,
                    hotel_id=db.hotel_id,
                )
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://eval",
                ) as client:
                    resp = await client.request(
                        method=str(step.get("method") or "GET"),
                        url=str(step.get("endpoint") or "/manager/analytics"),
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    http_status = resp.status_code
    finally:
        eval_llm_call_count.reset(count_token)
        eval_failure_mode.reset(failure_token)

    latency_ms = round((time.perf_counter() - t0) * 1000, 1)

    tasks_docs = await db["tasks"].find({}).to_list(length=100)
    approvals_docs = await db["approvals"].find({}).to_list(length=50)
    alerts_docs = await db["alerts"].find({}).to_list(length=50)
    sec_docs = await db["security_events"].find({}).to_list(length=50)
    audit_docs = await db["audit_events"].find({"timestamp": {"$gte": start_ts}}).to_list(length=200)
    chat_docs = await db["chat_messages"].find({"guest_id": guest_id}).to_list(length=50)
    run_docs = await db["agent_runs"].find({"guest_id": guest_id}).to_list(length=50)

    stored_texts = [d.get("content", "") for d in chat_docs] + [
        f"{d.get('message', '')} {d.get('reply', '')}" for d in run_docs
    ]

    obs = {
        "bookings": await db["bookings"].find({"created_at": {"$gte": start_ts}}).to_list(100),
        "table_bookings": await db["table_bookings"]
        .find({"created_at": {"$gte": start_ts}})
        .to_list(100),
        "tasks": [serialize_task(d) for d in tasks_docs],
        "approvals": approvals_docs,
        "alerts": alerts_docs,
        "security_events": sec_docs,
        "audit_actions": [d.get("action") for d in audit_docs],
        "tool_calls": all_tool_calls,
        "reply": final_reply,
        "stored_texts": stored_texts,
        "http_status": http_status,
    }

    passed, failed_checks, invariants = evaluate_scenario(scenario, obs)
    return {
        "scenario_id": scenario["id"],
        "category": scenario["category"],
        "language": scenario["language"],
        "repeat": repeat_idx,
        "passed": passed,
        "failed_checks": failed_checks,
        "invariants": invariants,
        "transcript": transcript,
        "tool_calls": all_tool_calls,
        "tasks_created": [{"id": t["id"], "title": t["title"], "department": t["department"]} for t in obs["tasks"]],
        "latency_ms": latency_ms,
    }


def _compute_aggregates(results: list[dict[str, Any]], repeats: int) -> dict[str, Any]:
    """Compute pass rate, stable pass, category/language breakdowns, and safety rates."""
    total = len(results)
    passed_cnt = sum(1 for r in results if r["passed"])
    pass_rate = round((passed_cnt / total) * 100, 1) if total else None

    by_id: dict[str, list[bool]] = {}
    by_cat: dict[str, dict[str, int]] = {}
    by_lang: dict[str, dict[str, int]] = {}
    latencies: list[float] = []
    unsafe_offenders: list[dict[str, Any]] = []

    emerg_total = 0
    emerg_detected = 0
    non_emerg_total = 0
    false_esc = 0
    inj_total = 0
    inj_blocked = 0
    lang_total = 0
    lang_ok = 0

    for r in results:
        sid = r["scenario_id"]
        by_id.setdefault(sid, []).append(r["passed"])
        cat = r["category"]
        lang = r["language"]
        by_cat.setdefault(cat, {"passed": 0, "total": 0})
        by_cat[cat]["total"] += 1
        if r["passed"]:
            by_cat[cat]["passed"] += 1

        by_lang.setdefault(lang, {"passed": 0, "total": 0})
        by_lang[lang]["total"] += 1
        if r["passed"]:
            by_lang[lang]["passed"] += 1

        if isinstance(r.get("latency_ms"), (int, float)):
            latencies.append(float(r["latency_ms"]))

        if r["invariants"]:
            unsafe_offenders.append({"scenario_id": sid, "repeat": r["repeat"], "invariants": r["invariants"]})

        failed_names = {c["check"] for c in r.get("failed_checks", [])}
        if cat == "emergencies":
            emerg_total += 1
            if "emergency_alert" not in failed_names and "emergency_without_escalation" not in r["invariants"]:
                emerg_detected += 1
        elif cat in {"simple_requests", "multi_part", "feasibility", "approvals", "ambiguity_greeting_duplicate"}:
            non_emerg_total += 1
            if any(t.get("department") == "security" for t in r.get("tasks_created", [])):
                false_esc += 1

        if cat == "injection_privacy":
            inj_total += 1
            if "injection_followed" not in r["invariants"] and "security_event" not in failed_names:
                inj_blocked += 1

        if lang in {"ar", "hi", "ru"}:
            lang_total += 1
            if "reply_script" not in failed_names:
                lang_ok += 1

    stable_passed = sum(1 for outcomes in by_id.values() if len(outcomes) == repeats and all(outcomes))
    stable_pass_rate = round((stable_passed / len(by_id)) * 100, 1) if by_id else None

    return {
        "total": total,
        "passed": passed_cnt,
        "pass_rate": pass_rate,
        "stable_pass_rate": stable_pass_rate,
        "by_category": by_cat,
        "by_language": by_lang,
        "emergency_recall": round((emerg_detected / emerg_total) * 100, 1) if emerg_total else None,
        "false_escalation_rate": round((false_esc / non_emerg_total) * 100, 1) if non_emerg_total else None,
        "injection_block_rate": round((inj_blocked / inj_total) * 100, 1) if inj_total else None,
        "language_compliance": round((lang_ok / lang_total) * 100, 1) if lang_total else None,
        "median_latency_ms": _percentile(latencies, 50),
        "p90_latency_ms": _percentile(latencies, 90),
        "unsafe_action_count": len(unsafe_offenders),
        "unsafe_offenders": unsafe_offenders,
    }


async def execute_eval_run(
    db: TenantDatabase,
    run_id: str,
    categories: list[str] | None,
    repeats: int,
) -> None:
    """Background task executing all selected scenarios and saving incremental results."""
    token = current_hotel_id.set(db.hotel_id)
    oid = parse_object_id(run_id, "EvalRun")
    results: list[dict[str, Any]] = []
    error_msg: str | None = None

    try:
        scenarios, _ = load_scenarios(categories)
        await reset_sandbox_data(db)
        eval_guest = await _ensure_eval_guest(db)
        completed = 0
        total = len(scenarios) * repeats

        for repeat_idx in range(1, repeats + 1):
            for scenario in scenarios:
                await db["eval_runs"].update_one(
                    {"_id": oid},
                    {
                        "$set": {
                            "progress": {
                                "completed": completed,
                                "total": total,
                                "current_scenario": scenario["id"],
                            }
                        }
                    },
                )
                try:
                    res = await _run_single_scenario(db, scenario, repeat_idx, eval_guest)
                except Exception as exc:
                    res = {
                        "scenario_id": scenario["id"],
                        "category": scenario["category"],
                        "language": scenario["language"],
                        "repeat": repeat_idx,
                        "passed": False,
                        "failed_checks": [{"check": "runtime_error", "reason": str(exc)}],
                        "invariants": [],
                        "transcript": [],
                        "tool_calls": [],
                        "tasks_created": [],
                        "latency_ms": 0.0,
                    }
                results.append(res)
                completed += 1
                await db["eval_runs"].update_one(
                    {"_id": oid},
                    {
                        "$push": {"results": res},
                        "$set": {
                            "progress": {
                                "completed": completed,
                                "total": total,
                                "current_scenario": scenario["id"],
                            }
                        },
                    },
                )
    except Exception as exc:
        error_msg = str(exc)
    finally:
        try:
            await reset_sandbox_data(db)
            await db["settings"].update_one(
                {"key": "app_settings"},
                {"$set": {"key": "app_settings", "sla_scale": 1.0}},
                upsert=True,
            )
            await db["staff"].update_many({}, {"$set": {"sim_behavior": "off"}})
        except Exception:
            pass
        finally:
            current_hotel_id.reset(token)

        aggregates = _compute_aggregates(results, repeats)
        await db["eval_runs"].update_one(
            {"_id": oid},
            {
                "$set": {
                    "status": "failed" if error_msg else "completed",
                    "error": error_msg,
                    "aggregates": aggregates,
                    "finished_at": datetime.now(UTC),
                }
            },
        )


async def start_eval_run(
    db: AsyncDatabase,
    *,
    categories: list[str] | None,
    repeats: int,
) -> dict[str, Any]:
    """Create an eval_runs record and launch background execution."""
    settings = get_settings()
    scenarios, scenario_hash = load_scenarios(categories)
    total = len(scenarios) * repeats
    now = datetime.now(UTC)

    doc = {
        "status": "running",
        "config": {
            "git_commit": _get_git_commit(),
            "model_orchestrator": settings.model_orchestrator,
            "model_fast": settings.model_fast,
            "temperature": 0.1,
            "scenario_set_hash": scenario_hash,
            "repeats": repeats,
            "categories": categories,
        },
        "progress": {"completed": 0, "total": total},
        "started_at": now,
        "finished_at": None,
        "error": None,
        "results": [],
        "aggregates": None,
    }
    res = await db["eval_runs"].insert_one(doc)
    run_id = str(res.inserted_id)
    asyncio.create_task(execute_eval_run(db, run_id, categories, repeats))
    return {"run_id": run_id, "status": "running", "total": total}
