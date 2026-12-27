from app.agent import _extract_table_slots_from_message
from app.safety import claims_dispatch


def test_dispatch_requires_evidence():
    assert claims_dispatch("Ваш запрос на два полотенца отправлен в службу горничных.")
    assert not claims_dispatch("Ваш запрос не отправлен.")
    assert claims_dispatch("I’ve also sent a request to the front desk.")


def test_any_restaurant_resolves_only_when_unique():
    options = [{"_id": "a", "name": "Cedar Bistro"}, {"_id": "b", "name": "Other"}]
    for count in (1, 2):
        slots, _ = _extract_table_slots_from_message(
            message="Book a table for 2 at any restaurant tonight at 20:00.",
            pending={}, rest_docs=options[:count], tz_name="Asia/Kolkata",
        )
        assert slots.get("restaurant_name") == ("Cedar Bistro" if count == 1 else None)
