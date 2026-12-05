"""Stop / wrong number / not interested / wants a person (Step 17a): word lists, no AI."""

from __future__ import annotations

import pytest

from app.services.agent import signals as S


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "stop",
        "Stop.",
        "please stop",
        "Stop messages",
        "stop messaging me",
        "Please stop sending these",
        "unsubscribe",
        "opt out",
        "don't message me again",
        "do not contact me",
        "band karo",
        "Messages band karo",
        "message mat bhejo",
        "mujhe pareshan mat karo",
        "बंद करो",
    ],
)
def test_stop(text):
    signal = S.detect(text)
    assert signal is not None and signal.kind == S.STOP
    assert signal.reason == "opted_out"


@pytest.mark.parametrize(
    "text",
    [
        "don't stop",
        "dont stop please",
        "I had to stop my studies in 2015",
        "band mat karo",
        "message band mat karo",
        "I stopped working last year",
        "Graduate",
        "",
    ],
)
def test_not_stop(text):
    signal = S.detect(text)
    assert signal is None or signal.kind != S.STOP


@pytest.mark.parametrize(
    "text",
    ["Wrong number", "wrong no.", "galat number hai", "I never enquired", "गलत नंबर"],
)
def test_wrong_number(text):
    assert S.detect(text).kind == S.WRONG_NUMBER


def test_wrong_number_wins_over_not_interested():
    assert S.detect("wrong number, not interested").kind == S.WRONG_NUMBER


@pytest.mark.parametrize(
    "text",
    [
        "not interested",
        "Not interested in this course",
        "I am no longer interested",
        "interest nahi hai",
        "mujhe koi interest nahi",
    ],
)
def test_not_interested(text):
    signal = S.detect(text)
    assert signal.kind == S.NOT_INTERESTED
    assert signal.reason == "not_interested"


@pytest.mark.parametrize(
    "text", ["Already joined another college", "admission le liya hai kahin aur"]
)
def test_enrolled_elsewhere(text):
    signal = S.detect(text)
    assert signal.kind == S.NOT_INTERESTED
    assert signal.reason == "enrolled_elsewhere"


@pytest.mark.parametrize(
    "text", ["I'm not interested in a loan", "loan mein interest nahi hai", "EMI works"]
)
def test_not_interested_in_something_else_is_no_signal(text):
    assert S.detect(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "Can I talk to a person?",
        "call me",
        "Yes, call me",
        "please give me a call after 7",
        "counsellor se baat karni hai",
        "mujhe call karo",
        "I want to speak to a counsellor",
    ],
)
def test_wants_a_person(text):
    assert S.detect(text).kind == S.HUMAN


@pytest.mark.parametrize("text", ["don't call me", "please don't call me, WhatsApp is fine"])
def test_dont_call_me_is_not_a_handover(text):
    assert S.detect(text) is None


def test_normalise_keeps_decimals_and_percent():
    assert S.normalise("B.Com, 7.8 CGPA / 64%!") == "b com 7.8 cgpa 64%"
