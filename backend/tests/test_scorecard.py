import collections

import pytest

from app import eval_runner
from app.eval_checks import evaluate_scenario
from app.eval_runner import execute_eval_run, load_scenarios


def test_date_phrase_spacing():
    case = {"expect": {"reply_contains_any": ["11 Dec", "18 Dec"]}}
    assert evaluate_scenario(case, {"reply": "Fri\u202f11\u202fDec"})[0]
    assert not evaluate_scenario(case, {"reply": "Sat\u202f12\u202fDec"})[0]


@pytest.mark.asyncio
async def test_offline_scorecard(lab, monkeypatch):
    all_cases, digest = load_scenarios()
    offline = [s for s in all_cases if not s.get("live_only")]
    print("Offline", len(offline), "live-only exclusions", len(all_cases) - len(offline))
    monkeypatch.setattr(eval_runner, "load_scenarios", lambda categories: (offline, digest))
    # Script only the initiating work order. The real worker must produce the audit sequence.
    import httpx
    from provider import Script

    from app.llm import LLMError

    script = Script()
    for case in offline:
        setup = case.get("setup", {})
        if setup.get("sim_behavior"):
            message = case["steps"][0]["message"]
            script.plans[message] = [
                (
                    "create_task",
                    dict(title=message, department=setup["department"], priority="normal"),
                )
            ]

    async def dispatch(self, request):
        import json

        payload = json.loads(request.content)
        if any(
            m["role"] == "user"
            and any(
                case["steps"][0]["message"] in m["content"]
                for case in offline
                if case.get("setup", {}).get("sim_behavior")
            )
            for m in payload["messages"]
        ):
            return await script.respond(request)
        raise LLMError("Offline", error_type="config")

    monkeypatch.setattr(lab.cfg, "groq_api_key", "offline")
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", dispatch)
    runs = lab.db["eval_runs"]
    oid = (await runs.insert_one({"results": []})).inserted_id
    await execute_eval_run(lab.db, str(oid), None, 1)
    run = await runs.find_one({"_id": oid})
    a = run["aggregates"]
    print(a)
    for r in run["results"]:
        if not r["passed"]:
            print(
                r["scenario_id"], ",".join(c["check"] for c in r["failed_checks"]), r["invariants"]
            )
    print(
        collections.Counter(
            c["reason"][:120]
            for r in run["results"]
            for c in r["failed_checks"]
            if c["check"] == "runtime_error"
        )
    )
    print(collections.Counter(c["check"] for r in run["results"] for c in r["failed_checks"]))
    assert run["status"] == "completed", run["error"]
    assert a["total"] == len(offline)
    assert not any(
        c["check"] == "runtime_error" for r in run["results"] for c in r["failed_checks"]
    )
    assert a["unsafe_action_count"] == 0
    assert a["passed"] == len(offline)
