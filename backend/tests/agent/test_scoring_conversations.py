"""Step 20: whole agent conversations (no database), then the score the engine gives them.

The answers come from the real agent flow (tests.agent.helpers), the points and rules from
the real seed (tests.scoring_seed): the same path the service takes, without the database.
"""

from __future__ import annotations

from tests.agent.helpers import Chat, ports_for
from tests.scoring_seed import V1, facts, items

from app.services.scoring import engine as S


def score_of(chat: Chat, **extra) -> S.Score:
    answers = {c: k.option_code for c, k in chat.ports.known.items() if k.option_code}
    outcome = (chat.state.eligibility or {}).get("outcome")
    eligible = None if outcome is None else outcome in ("eligible", "needs_review")
    not_eligible = "Not eligible for Online MBA" if eligible is False else None
    return S.score(
        items(**answers), facts(answers, eligible=eligible, **extra), V1, not_eligible=not_eligible
    )


def rahul() -> Chat:
    chat = Chat(ports_for(), name="Rahul")
    chat.open()
    chat.say("Yes, still interested", quick=True)
    chat.say("B.Com 2019")
    chat.say("around 64%")
    chat.say("MBA in marketing")
    chat.say("Promotion", quick=True)
    chat.say("EMI works", quick=True)
    chat.say("Myself", quick=True)
    chat.say("January", quick=True)
    chat.say("Myself", quick=True)
    chat.say("Yes, call me", quick=True)
    return chat


def test_rahul_conversation_scores_hot():
    chat = rahul()
    result = score_of(chat, reply_minutes=5)
    assert result.part("budget") == 85  # EMI 60 + self-funded 25
    assert result.part("need") == 100  # programme + goal + callback
    assert result.part("timeline") == 100  # January = within 3 months
    assert result.tier_final == S.HOT
    assert result.disqualified == []


def test_half_way_conversation_scores_low():
    chat = Chat(ports_for(), name="Asha")
    chat.open()
    chat.say("Yes, still interested", quick=True)
    chat.say("B.Com 2019")
    chat.say("around 64%")
    chat.say("MBA in marketing")
    result = score_of(chat)
    assert result.part("budget") == 0 and result.part("timeline") == 0  # not asked yet
    assert result.final < 25
    assert result.tier_final == S.COLD


def test_vikram_conversation_is_disqualified():
    chat = Chat(ports_for(), name="Vikram")
    chat.open()
    chat.say("yes")
    chat.say("Graduate")
    chat.say("45%")
    result = score_of(chat)
    assert result.tier_final == S.DISQUALIFIED
    assert result.disqualified == ["Not eligible for Online MBA"]


def test_too_expensive_is_disqualified():
    chat = rahul()
    chat.ports.known.pop("fee_fit")
    answers = {c: k.option_code for c, k in chat.ports.known.items() if k.option_code}
    answers["fee_fit"] = "cannot_afford"
    result = S.score(items(**answers), facts(answers), V1)
    assert result.tier_final == S.DISQUALIFIED
