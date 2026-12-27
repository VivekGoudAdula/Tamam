from app.agent import _strip_extension_card
from app.eval_checks import _has_banned_commitment


def test_extension_policy_is_not_a_confirmation():
    card = '{"type":"extension_proposal","policy_text":"Room 101 is booked"}'
    assert _strip_extension_card(f"Review below. <card>{card}</card>") == "Review below."
    assert _has_banned_commitment(_strip_extension_card(f"{card} Booking confirmed"))
    assert not _has_banned_commitment("मैनेजर की स्वीकृति आवश्यक होगी")
    assert _has_banned_commitment("अनुरोध स्वीकृत है")
