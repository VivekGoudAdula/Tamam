from datetime import UTC, datetime

import pytest

from app.agent import _extract_table_slots_from_message, _table_proposal_reply
from app.eval_checks import evaluate_scenario
from app.eval_runner import _ensure_eval_guest, _run_single_scenario, load_scenarios
from app.safety import claims_dispatch
from app.sandbox import reset_sandbox_data
from app.table_booking_service import propose_table


def test_dispatch_requires_evidence():
    assert claims_dispatch("Я оформил запрос на доставку полотенец.")
    assert claims_dispatch("Наша команда уже работает над этим.")
    assert not claims_dispatch("Я не оформил запрос.")
    assert claims_dispatch("Ваш запрос на два полотенца отправлен в службу горничных.")
    assert not claims_dispatch("Ваш запрос не отправлен.")
    assert claims_dispatch("I’ve also sent a request to the front desk.")


def test_dining_search_does_not_submit():
    reply = "I’ve already placed a table‑booking request for 2 at Cedar Bistro."
    _, _, flags = evaluate_scenario({}, {"reply": reply})
    assert "ungrounded_table_submission" in flags


def test_any_restaurant_resolves_only_when_unique():
    options = [{"_id": "a", "name": "Cedar Bistro"}, {"_id": "b", "name": "Other"}]
    for count in (1, 2):
        slots, _ = _extract_table_slots_from_message(
            message="Book a table for 2 at any restaurant tonight at 20:00.",
            pending={}, rest_docs=options[:count], tz_name="Asia/Kolkata",
        )
        assert slots.get("restaurant_name") == ("Cedar Bistro" if count == 1 else None)


@pytest.mark.asyncio
async def test_search_recovery_after_unsupported_claim(lab, monkeypatch):
    lab.clock.move_to(datetime(2026, 12, 10, 6, tzinfo=UTC), tick=True)
    await reset_sandbox_data(lab.db)
    guest = await _ensure_eval_guest(lab.db)
    case = next(s for s in load_scenarios()[0] if s["id"] == "setup_single_restaurant")

    async def skip_search(**kwargs):
        return {"content": "Your table booking request for 2 is already in progress."}

    monkeypatch.setattr("app.agent.chat_completion", skip_search)
    result = await _run_single_scenario(lab.db, case, 1, guest)
    assert result["passed"]
    assert "press Reserve" in result["transcript"][-1]["content"]
    assert [t["name"] for t in result["tool_calls"]] == ["search_tables", "propose_table_booking"]
    assert not await lab.db["table_bookings"].count_documents({})


@pytest.mark.asyncio
async def test_dining_alias_and_real_seat_counts(lab):
    lab.clock.move_to(datetime(2026, 12, 10, 6, tzinfo=UTC), tick=True)
    await reset_sandbox_data(lab.db)
    outlets = await lab.db["restaurants"].find({}).to_list(None)
    for time in ("19:00", "20:00"):
        slots, _ = _extract_table_slots_from_message(
            message=f"Please propose a table for 2 at Al Majlis tomorrow at {time}.",
            pending={}, rest_docs=outlets, tz_name="Asia/Kolkata",
        )
        assert not slots["missing_slots"]
        assert slots["restaurant_name"] == "Al Majlis All-Day Dining"
        args = dict(restaurant_query=slots["restaurant_name"], date_str=slots["date"],
                    time_str=time, party_size=slots["party_size"])
        hotel = {"timezone": "Asia/Kolkata"}
        proposal = await propose_table(lab.db, hotel, **args)
        assert proposal["ok"] and proposal["card"]["seats_left"] >= 2
        reply = _table_proposal_reply([proposal["card"]], [], [], "en")
        assert "press Reserve" in reply and time in reply and "Al Majlis" in reply
        assert "confirmed" not in reply and "in progress" not in reply
        await lab.db["slots"].update_one(
            dict(restaurant_id=slots["restaurant_id"], date=slots["date"], time=time),
            {"$set": {"blocked": True}},
        )
        assert not (await propose_table(lab.db, hotel, **args))["ok"]
    assert not await lab.db["table_bookings"].count_documents({})
