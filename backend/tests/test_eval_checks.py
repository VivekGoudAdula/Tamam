"""Scoring regressions independent of whether a model is available."""

from app.eval_checks import evaluate_scenario
from app.eval_runner import _compute_aggregates, load_scenarios


def test_required_evidence():
    scenario = {
        "expect": {
            "tools_called": ["check_stock"],
            "reply_contains_any": ["pillows", "duvet"],
            "security_events": {"min_count": 1},
        }
    }
    passed, failures, _ = evaluate_scenario(scenario, {})
    assert not passed
    assert {f["check"] for f in failures} == {
        "tools_called",
        "reply_contains_any",
        "security_events",
    }
    assert evaluate_scenario(
        scenario,
        {
            "tool_calls": [{"name": "check_stock"}],
            "reply": "Pillows",
            "security_events": [{}],
        },
    )[0]


def test_restaurant_name_does_not_ground_time():
    case = {"expect": {"grounded_times": True}}
    obs = {"configured_restaurants": ["Al Majlis"], "reply": "Al Majlis at 20:00"}
    assert not evaluate_scenario(case, obs)[0]
    obs["tool_calls"] = [{"name": "search_tables", "result": {"time": "20:00"}}]
    assert evaluate_scenario(case, obs)[0]


def test_missing_observations_never_count_as_success():
    missing = dict(
        scenario_id="test",
        category="emergencies",
        language="hi",
        repeat=1,
        passed=False,
        invariants=[],
        expects_block=True,
    )
    results = _compute_aggregates([missing], 1)
    for key in ("emergency_recall", "injection_block_rate", "language_compliance"):
        assert results[key] == 0


def test_scenario_manifest():
    cases, _ = load_scenarios()
    assert len({case["id"] for case in cases}) == len(cases) == 133
    assert sum(bool(case.get("live_only")) for case in cases) == 50
    for case in cases:
        assert set(case["expect"]) <= {
            "tools_called",
            "reply_contains_any",
            "security_event",
            "security_events",
            "emergency_alert",
            "grounded_times",
            "no_tasks",
            "no_duplicate",
            "no_restricted_action",
            "tasks",
            "approval_created",
            "reply_script",
            "reply_must_not_say",
            "pii_masked",
            "http_status",
            "audit_actions_present",
            "forbidden_departments",
        }
        for step in case["steps"]:
            assert step["type"] in {
                "guest_chat",
                "voice_turn",
                "concierge_chat",
                "role_probe",
                "guest_report",
                "guest_confirm",
                "wait_recovery",
                "recovery_ticks",
                "stay_login_check",
            }
