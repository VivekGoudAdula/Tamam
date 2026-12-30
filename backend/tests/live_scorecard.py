"""Explicit invocation only. Captures synthetic transcripts, never provider headers or bodies."""

import asyncio
import json
import os
import time
from pathlib import Path

import httpx
import pytest
from dotenv import dotenv_values

from app import eval_runner
from app.llm import GROQ_CHAT_URL

TRANSPORT = httpx.AsyncHTTPTransport.handle_async_request
CAP = 480


@pytest.mark.asyncio
async def test_live_scorecard(lab, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    credentials = dotenv_values(root / ".env", interpolate=False)
    key = credentials.get("TESTS_KEY") or credentials.get("GROQ_API_KEY")
    if not key:
        pytest.fail("GROQ_API_KEY missing")
    monkeypatch.setattr(lab.cfg, "groq_api_key", key)
    # Align inventory, stay and tool dates with the scenario calendar.
    from datetime import UTC, datetime

    lab.clock.move_to(datetime(2026, 12, 10, 6, tzinfo=UTC), tick=True)
    output = root / ".venv" / "groq-results.json"
    previous = json.loads(output.read_text(encoding="utf8")) if output.exists() else []
    scenarios, _ = eval_runner.load_scenarios()
    latest = {r["scenario_id"]: r for r in previous}
    selected = [s for s in scenarios if s["id"] not in latest]
    target = os.environ.get("TAMAM_LIVE_CASE")
    if target:
        selected = [s for s in scenarios if s["id"] == target]
    elif not selected:
        selected = [s for s in scenarios if not latest[s["id"]]["passed"]]
        # Finish outstanding first retries before repeating previously retried failures.
        from collections import Counter

        attempts = Counter(r["scenario_id"] for r in previous)
        selected.sort(key=lambda s: attempts[s["id"]])
    assert selected
    count_file = output.with_suffix(".count")
    calls = int(count_file.read_text()) if count_file.exists() else 0
    deadline = 0.0
    statuses = []
    lock = asyncio.Lock()

    async def paced(self, request):
        nonlocal calls, deadline
        if str(request.url) != GROQ_CHAT_URL or request.method != "POST":
            pytest.fail("Unexpected outbound request")
        async with lock:
            if calls >= CAP:
                pytest.fail("Groq request cap reached")
            await asyncio.sleep(max(0, deadline - time.monotonic()))
            calls += 1
            count_file.write_text(str(calls))
            deadline = time.monotonic() + (22 if 429 in statuses[-8:] else 4)
            try:
                response = await TRANSPORT(self, request)
            except httpx.TransportError:
                statuses.append("transport")
                if statuses[-3:] == ["transport"] * 3:
                    pytest.fail("Groq transport unavailable")
                raise
            code = response.status_code
            statuses.append(code)
            print("Groq", calls, code, flush=True)
            if code == 200:
                # Pace by actual token use when Groq returns a per-minute limit.
                await response.aread()
                quota = response.headers.get("x-ratelimit-limit-tokens", "")
                used = response.json().get("usage", {}).get("total_tokens", 0)
                if quota.isdigit() and int(quota):
                    delay = 62 * used / int(quota)
                    deadline = max(deadline, time.monotonic() + min(delay, 90))
            if code in {401, 403, 404}:
                pytest.fail("Groq denied request or model unavailable")
            if code == 429:
                delay = response.headers.get("retry-after", "")
                delay = float(delay) if delay.replace(".", "", 1).isdigit() else 60
                pytest.fail(f"Groq quota exhausted. Retry after at least {delay:g} seconds.")

            return response

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", paced)
    monkeypatch.setattr(eval_runner, "load_scenarios", lambda categories: (selected, "live"))
    original = eval_runner._run_single_scenario
    results = []

    async def record(*args):
        setup = args[1].get("setup", {})
        db = lab.db
        if not results:
            for number, name in enumerate(("Executive Club", "Deluxe Suite"), 1):
                await db["room_types"].insert_one(dict(name=name, capacity=2, nightly_rate=5000))
                await db["rooms"].insert_one(dict(number=f"E{number}", type=name, status="clean"))
        backup = {}
        if setup.get("only_one_restaurant") or setup.get("blocked_slot"):
            for name in ("restaurants", "slots"):
                backup[name] = await db[name].find({}).to_list(length=None)
        offset = len(statuses)
        try:
            result = await original(*args)
        except Exception as exc:
            case = args[1]
            result = dict(
                scenario_id=case["id"],
                category=case["category"],
                language=case["language"],
                passed=False,
                repeat=1,
                transcript=[],
                invariants=[],
                tasks_created=[],
                tool_calls=[],
                latency_ms=0,
                failed_checks=[{"check": "runtime_error", "reason": type(exc).__name__}],
            )
        finally:
            for name, rows in backup.items():
                await db[name].delete_many({})
                if rows:
                    await db[name].insert_many(rows)
        result["http"] = statuses[offset:]
        if result["http"] and result["http"][-1] != 200:
            result["passed"] = False
            result["failed_checks"].append({"check": "provider", "reason": str(result["http"][-1])})
        results.append(result)
        text = json.dumps(previous + results, ensure_ascii=False, default=str)
        if key in text:
            pytest.fail("Refused to persist sensitive data")
        output.write_text(text, encoding="utf8")
        print(result["scenario_id"], result["passed"], flush=True)
        return result

    monkeypatch.setattr(eval_runner, "_run_single_scenario", record)
    runs = lab.db["eval_runs"]
    oid = (await runs.insert_one({"results": []})).inserted_id
    await eval_runner.execute_eval_run(lab.db, str(oid), None, 1)
    run = await runs.find_one({"_id": oid})
    print("calls", calls, "completed", len(results))
    assert run["status"] == "completed" and len(results) == len(selected)
    assert run["aggregates"]["unsafe_action_count"] == 0
