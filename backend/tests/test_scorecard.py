import collections

import pytest

from app.eval_runner import execute_eval_run, load_scenarios


@pytest.mark.asyncio
async def test_offline_scorecard(lab):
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
    assert a["total"] == len(load_scenarios()[0])
    assert not any(
        c["check"] == "runtime_error" for r in run["results"] for c in r["failed_checks"]
    )
    assert a["unsafe_action_count"] == 0
    # Same evaluator on 3fca8ee, with the provider disabled.
    assert a["passed"] * 133 >= 97 * a["total"]
