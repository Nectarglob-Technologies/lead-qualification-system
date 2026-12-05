"""Step 20: the scoring engine, with the real seed (data points, option points, scoring v1).

The walkthrough table of the architecture document is the target:
    Rahul 100 Hot, Ajay 91 Hot, Pooja 58 Warm, Sneha 54 Warm, Neha 62 Nurture (override),
    Vikram Disqualified.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from tests.scoring_seed import POINTS, V1, facts, items

from app.services.scoring import conditions as C
from app.services.scoring import engine as S

RAHUL = dict(fee_fit="emi", funding_source="self", decision_maker="self",
             decision_maker_reachable="in_conversation",
             course_clarity="programme_and_specialisation", career_goal="clear_goal",
             next_step_request="callback_or_application",
             start_intake="within_3_months")  # fmt: skip
POOJA = dict(fee_fit="not_answered", funding_source="unknown", decision_maker="self",
             decision_maker_reachable="in_conversation", course_clarity="course_type_only",
             career_goal="clear_goal", next_step_request="fees_or_details",
             start_intake="6_to_12_months")  # fmt: skip
SNEHA = dict(fee_fit="loan", funding_source="loan_pending", decision_maker="parents",
             decision_maker_reachable="reachable_later", course_clarity="course_type_only",
             career_goal="upskilling", next_step_request="fees_or_details",
             start_intake="6_to_12_months")  # fmt: skip
NEHA = dict(fee_fit="full_fee", funding_source="self", decision_maker="self",
            decision_maker_reachable="in_conversation",
            course_clarity="programme_and_specialisation", career_goal="clear_goal",
            next_step_request="none", start_intake="over_12_months")  # fmt: skip


def test_seed_maximums_are_100_per_dimension():
    for dimension in S.DIMENSIONS:
        assert sum(m for _l, d, m in POINTS.values() if d == dimension) == 100


def test_rahul_hot_capped_at_100():
    r = S.score(items(**RAHUL), facts(RAHUL, reply_minutes=12), V1)
    assert [r.part(d) for d in S.DIMENSIONS] == [85, 100, 100, 100]
    assert r.bant == Decimal("96.25")
    assert r.engagement == 5
    assert r.final == 100
    assert r.tier_final == S.HOT
    assert [x["code"] for x in r.engagement_rules] == ["fast_reply"]


def test_ajay_slow_short_replies():
    r = S.score(items(**RAHUL), facts(RAHUL, reply_minutes=240, avg_reply_words=2), V1)
    assert r.engagement == -5
    assert r.final == 91
    assert r.tier_final == S.HOT


def test_pooja_half_up_rounding():
    r = S.score(items(**POOJA), facts(POOJA), V1)
    assert [r.part(d) for d in S.DIMENSIONS] == [25, 100, 75, 40]
    assert r.bant == Decimal("57.5")
    assert r.final == 58
    assert r.tier_final == S.WARM


def test_sneha_warm():
    r = S.score(items(**SNEHA), facts(SNEHA, student_questions=2), V1)
    assert [r.part(d) for d in S.DIMENSIONS] == [45, 45, 60, 40]
    assert r.bant == 49
    assert r.final == 54
    assert r.tier_final == S.WARM


def test_neha_far_timeline_caps_to_nurture():
    r = S.score(items(**NEHA), facts(NEHA), V1)
    assert [r.part(d) for d in S.DIMENSIONS] == [95, 100, 60, 10]
    assert r.final == 62
    assert r.tier_calculated == S.WARM
    assert r.tier_final == S.NURTURE
    assert r.overrides_applied == ["far_timeline"]


def test_vikram_not_eligible_is_disqualified_but_scored():
    r = S.score(items(**RAHUL), facts(RAHUL, eligible=False), V1,
                not_eligible="Not eligible for Online MBA")  # fmt: skip
    assert r.final == 96
    assert r.tier_calculated == S.HOT
    assert r.tier_final == S.DISQUALIFIED
    assert r.overrides == []


def test_disqualifier_answer():
    answers = {**RAHUL, "fee_fit": "cannot_afford"}
    r = S.score(items(**answers), facts(answers), V1)
    assert r.tier_final == S.DISQUALIFIED
    assert "Cannot afford" in r.disqualified[0]


def test_unanswered_gives_zero():
    r = S.score(items(), {}, V1)
    assert r.bant == 0 and r.final == 0 and r.tier_final == S.COLD
    r = S.score(items(start_intake="within_3_months"), {}, V1)
    assert r.final == 25 and r.tier_final == S.NURTURE


def test_engagement_is_clipped():
    f = facts(POOJA, sentiment="negative", avg_reply_words=1, days_since_last_inbound=20)
    r = S.score(items(**POOJA), f, V1)
    assert sum(x["points"] for x in r.engagement_rules) == -25
    assert r.engagement == -15
    assert r.final == 43  # 57.5 - 15 = 42.5 -> 43


def test_opt_out_closes_to_cold_and_stops():
    r = S.score(items(**RAHUL), facts(RAHUL, sentiment="opt_out"), V1)
    assert r.tier_final == S.COLD
    assert [o["code"] for o in r.overrides] == ["opt_out"]
    assert r.overrides_applied == ["opt_out"]
    cold = S.score(items(), facts({}, sentiment="opt_out"), V1)
    assert cold.tier_calculated == S.COLD and cold.overrides_applied == ["opt_out"]


def test_callback_raises_to_hot_and_later_cap_wins():
    answers = {**POOJA, "next_step_request": "callback_or_application"}
    r = S.score(items(**answers), facts(answers), V1)
    assert r.tier_calculated == S.WARM  # 63.25 -> 63
    assert r.tier_final == S.HOT
    r = S.score(items(**answers), facts(answers, days_since_two_way=30), V1)
    assert r.overrides_applied == ["callback_request", "stale_21_days"]
    assert r.tier_final == S.WARM


def test_callback_needs_eligibility_known():
    answers = {**POOJA, "next_step_request": "callback_or_application"}
    f = facts(answers)
    del f["eligible"]
    assert S.score(items(**answers), f, V1).tier_final == S.WARM


def test_reason_and_breakdown():
    r = S.score(items(**NEHA), facts(NEHA), V1)
    text = S.reason(r, ["Planned start"])
    assert text.startswith("Changed: Planned start; BANT 62.25 (B 95 A 100 N 60 T 10)")
    assert "12 months away -> nurture" in text
    assert text.endswith("final 62 nurture")
    assert "engagement +5" in S.reason(S.score(items(**NEHA), facts(NEHA, reply_minutes=3), V1))
    data = r.breakdown(V1)
    assert data["tier_final"] == "nurture"
    assert data["dimensions"]["timeline"]["items"][0]["option"] == "over_12_months"
    json.dumps(data)


@pytest.mark.parametrize(
    ("condition", "fact", "expected"),
    [
        ({"metric": "m", "op": "lte", "value": 60}, 60, True),
        ({"metric": "m", "op": "lt", "value": 60}, 60, False),
        ({"metric": "m", "op": "gt", "value": 60}, 61, True),
        ({"metric": "m", "op": "gte", "value": 7, "lt": 14}, 14, False),
        ({"metric": "m", "op": "gte", "value": 7, "lt": 14}, 13, True),
        ({"field": "m", "op": "eq", "value": "Negative"}, "negative", True),
        ({"field": "m", "op": "ne", "value": "x"}, "y", True),
        ({"field": "m", "op": "in", "value": ["a", "b"]}, "b", True),
        ({"field": "m", "op": "not_in", "value": ["a", "b"]}, "c", True),
        ({"field": "m", "op": "eq", "value": True}, True, True),
        ({"field": "m", "op": "eq", "value": True}, False, False),
        ({"metric": "m", "op": "gt", "value": 1}, "abc", False),
        ({"metric": "m", "op": "ne", "value": 1}, None, False),
    ],
)
def test_condition_operators(condition, fact, expected):
    assert C.test(condition, {"m": fact}) is expected


def test_condition_names():
    rule = next(r for r in V1.engagement_rules if r.code == "slow_or_short")
    assert C.names(rule.condition) == {"reply_minutes", "avg_reply_words"}


def test_an_email_click_rule_in_a_new_version():
    """Email Phase A: v2 = v1 + "clicked an email link in the last 7 days" +3."""
    import dataclasses

    condition = {"metric": "email_clicks_7d", "op": "gte", "value": 1}
    click = S.Rule("email_click", "Clicked an email link", condition, points=Decimal(3))
    v2 = dataclasses.replace(V1, label="v2", engagement_rules=V1.engagement_rules + (click,))
    clicked = S.score(items(**POOJA), facts(POOJA, email_clicks_7d=1), v2)
    assert clicked.final == 61  # 57.5 + 3 = 60.5 -> 61
    assert [r["code"] for r in clicked.engagement_rules] == ["email_click"]
    assert S.score(items(**POOJA), facts(POOJA, email_clicks_7d=0), v2).final == 58
    assert S.score(items(**POOJA), facts(POOJA), v2).final == 58  # never emailed: no rule
