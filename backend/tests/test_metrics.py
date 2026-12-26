from datetime import UTC, datetime, timedelta

import pytest
from test_journey import PUBLIC, arrive, ok, prepare, user
from test_recovery import task

from app.analytics import METRIC_DEFINITIONS
from app.checkout_feedback_service import process_checkout_and_feedback_tick

pytestmark = pytest.mark.asyncio


async def test_overview(lab):
    db = lab.db
    # The hotel is already on Tuesday while the server is still on Monday.
    now = datetime(2030, 1, 7, 20, tzinfo=UTC)
    lab.clock.move_to(now)
    manager = await user(db, "manager", "Rosa")
    await task(db)
    closed = await task(db)

    def ago(minutes):
        return now - timedelta(minutes=minutes)

    await db["tasks"].update_one(
        closed,
        {
            "$set": dict(
                created_at=ago(12),
                assigned_at=ago(10),
                acknowledged_at=ago(8),
                completed_at=ago(2),
                ack_due_at=ago(9),
                complete_due_at=ago(1),
                status="completed",
                verification="confirmed",
                reminders=2,
                reassign_count=1,
                reopen_count=1,
            )
        },
    )
    await db["tasks"].update_one({"status": "open"}, {"$set": {"status": "queued"}})
    yesterday = await task(db)
    await db["tasks"].update_one(yesterday, {"$set": dict(created_at=ago(200), status="cancelled")})
    for status in ["approved", "rejected"]:
        await db["approvals"].insert_one(dict(status=status, created_at=now))
    await db["agent_runs"].insert_one(dict(latency_ms=42, fallback_used=True, created_at=now))
    await db["security_events"].insert_one(dict(created_at=now))
    await db["translations"].insert_one(dict(rating="up", created_at=now))
    await db["feedback_requests"].insert_one(
        dict(status="submitted", overall_rating=4, token_sealed="private-fixture", created_at=now)
    )
    await db["table_bookings"].insert_one(
        dict(
            status="confirmed",
            date="2030-01-08",
            party_size=3,
            guest_email="private-fixture",
            created_at=now,
        )
    )
    endpoint = "/manager/analytics"
    data = ok(await lab.api.get(endpoint, params={"range": "today"}, headers=manager))

    def metrics(node):
        if isinstance(node, dict):
            if "metric" in node:
                yield node["metric"], node["value"]
            else:
                for obj in node.values():
                    yield from metrics(obj)

    values = dict(metrics(data))
    assert set(values) == set(METRIC_DEFINITIONS)
    assert data["tasks_per_hour"][-1]["label"] == "01:30"
    values["feedback.average_rating"] = data["feedback_kpis"]["average_rating"]
    values["dining.covers_today"] = data["covers_today"]
    # Expected displayed value and backing rows for the non-count metrics.
    special = {
        "response.created_to_assigned": (2, 1),
        "response.assigned_to_acknowledged": (2, 1),
        "response.acknowledged_to_completed": (6, 1),
        "response.created_to_completed": (10, 1),
        "sla.breach_rate": (50, 1),
        "sla.ack_on_time_pct": (0, 0),
        "sla.complete_on_time_pct": (100, 1),
        "recovery.reopened_pct": (100, 1),
        "recovery.reminders": (2, 1),
        "verification.verified_pct": (100, 1),
        "agent.translation_approval_pct": (100, 1),
        "agent.median_latency_ms": (42, 1),
        "feedback.average_rating": (4, 1),
        "dining.covers_today": (3, 1),
    }
    counts = {
        "requests.total": 2,
        "requests.open_now": 1,
        "requests.completed": 1,
        "sla.breaches": 1,
        "recovery.reassignments": 1,
        "recovery.recovered_without_manager": 1,
        "verification.verified": 1,
        "agent.tasks_created": 2,
        "agent.approvals_requested": 2,
        "agent.approvals_approved": 1,
        "agent.approvals_rejected": 1,
        "agent.injections_blocked": 1,
        "agent.fallbacks_used": 1,
    }
    for key, value in values.items():
        res = await lab.api.get(
            endpoint + "/drilldown", params={"range": "today", "metric": key}, headers=manager
        )
        assert "private-fixture" not in res.text
        rows = ok(res)["items"]
        count = counts.get(key, 0)
        assert (value, len(rows)) == special.get(key, (count, count)), key
        if rows and ok(res)["kind"] == "tasks" and key != "requests.open_now":
            assert str(yesterday["_id"]) not in {row["id"] for row in rows}


async def test_timers(lab):
    await arrive(lab)
    db = lab.db
    await db["settings"].insert_one({"key": "hotel_profile", "check_out_time": "10:00"})
    stay = await db["reservations"].find_one({})
    lab.clock.move_to(stay["check_out"].replace(hour=7, minute=29, tzinfo=UTC))
    await process_checkout_and_feedback_tick(db, lab.hotel)
    assert not await db["feedback_requests"].count_documents({})
    lab.clock.shift(timedelta(minutes=2))
    await process_checkout_and_feedback_tick(db, lab.hotel)
    await process_checkout_and_feedback_tick(db, lab.hotel)
    assert await db["feedback_requests"].count_documents({}) == 1
    assert await db["audit_events"].find_one({"action": "checkout.auto"})
    assert await db["tasks"].count_documents({"source": "system"}) == 1


async def test_limits(lab):
    data = await prepare(lab)
    for n in range(31):
        response = await lab.api.get(
            PUBLIC + "/availability",
            params={"check_in": data["check_in"], "check_out": data["check_out"]},
        )
        assert response.status_code == (200 if n < 30 else 429)
    for n in range(11):
        response = await lab.api.post(
            "/auth/forgot-password", json={"email": "unknown@example.com"}
        )
        assert response.status_code == (200 if n < 10 else 429)
    assert not lab.mail
