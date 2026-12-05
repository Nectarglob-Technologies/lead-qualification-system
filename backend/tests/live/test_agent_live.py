"""Step 17a with a real Azure AI Foundry call: the AI reads what the rules cannot.

Run with:  scripts\test.ps1 -Live      (a few hundred tokens per test)
Skipped automatically while AI_PROVIDER=fake. No database needed.
"""

from __future__ import annotations

import pytest
from tests.agent.helpers import TODAY, seed_setup

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def gateway():
    from app.ai.gateway import build_gateway
    from app.core.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    if settings.ai_provider != "foundry":
        pytest.skip("AI_PROVIDER is not 'foundry' in .env")
    problems = settings.ai_config_problems()
    if problems:
        pytest.fail("AI settings incomplete: " + "; ".join(problems))
    return build_gateway(settings)


def understand(gateway, text, current, open_codes):
    from app.ai.prompts import load_prompt
    from app.services.agent import understand as U

    setup = seed_setup()
    prompt = load_prompt("conversation_understand")
    values = U.ai_prompt_values(text, setup, current, open_codes, TODAY, "en")
    result = gateway.generate_structured(
        U.AiUnderstanding, prompt.render(**values), max_tokens=500, purpose="live_test",
        prompt_ref=prompt.ref,
    )  # fmt: skip
    return U.apply_ai(result.data, setup, set(open_codes) | {current})


def test_live_reads_qualification_percentage_and_experience(gateway):
    text = (
        "I completed my commerce degree from Delhi University in 2019, scored sixty four "
        "percent, and since then I have been in FMCG sales for about four years"
    )
    result = understand(
        gateway,
        text,
        "highest_qualification",
        ["highest_qualification", "graduation_pct", "work_experience_years"],
    )
    found = {a.code: a for a in result.answers}
    assert found["highest_qualification"].option_code == "graduate"
    assert found["graduation_pct"].number == pytest.approx(64)
    assert found["work_experience_years"].number == pytest.approx(4)


def test_live_hinglish_fee_answer(gateway):
    result = understand(
        gateway, "ek saath itna paisa nahi hai, mahine ke hisaab se de sakta hoon", "fee_fit",
        ["fee_fit"],
    )  # fmt: skip
    assert [a.option_code for a in result.answers] == ["emi"]
    assert result.language == "hi"


def test_live_wanted_course_is_not_the_qualification(gateway):
    result = understand(
        gateway, "I want to do the MBA because my manager suggested it", "highest_qualification",
        ["highest_qualification", "career_goal"],
    )  # fmt: skip
    assert not any(a.code == "highest_qualification" for a in result.answers)


def test_live_answer_from_passages_passes_the_checks(gateway):
    """Step 17b: a real answer from the sample passages, checked by code."""
    from tests.agent.helpers import SAMPLE_KB

    from app.ai.prompts import load_prompt
    from app.services.agent import answers as A

    passages = list(SAMPLE_KB)
    prompt = load_prompt("conversation_answer")
    values = A.prompt_values(
        "What is the fee for the online MBA and can I pay in EMI?",
        passages, language="en", brand="Yangpoo", programme="Online MBA",
    )  # fmt: skip
    result = gateway.generate_structured(
        A.AiAnswerOut, prompt.render(**values), max_tokens=400, purpose="live_test",
        prompt_ref=prompt.ref,
    )  # fmt: skip
    checked = A.check(result.data, passages)
    assert checked.status == A.ANSWERED, checked.reason
    assert "1,60,000" in checked.text or "160000" in checked.text.replace(",", "")
    assert checked.sources[0]["chunk_id"] == 101


def test_live_unrelated_question_is_not_answered(gateway):
    from tests.agent.helpers import SAMPLE_KB

    from app.ai.prompts import load_prompt
    from app.services.agent import answers as A

    prompt = load_prompt("conversation_answer")
    values = A.prompt_values(
        "Is there a hostel on campus?", list(SAMPLE_KB), language="en", brand="Yangpoo",
        programme="Online MBA",
    )  # fmt: skip
    result = gateway.generate_structured(
        A.AiAnswerOut, prompt.render(**values), max_tokens=400, purpose="live_test",
        prompt_ref=prompt.ref,
    )  # fmt: skip
    assert A.check(result.data, list(SAMPLE_KB)).status == A.NO_ANSWER


def test_live_conversation_analysis_passes_the_checks(gateway):
    """Step 19: a real analysis of a Rahul chat; every check passes, nothing invented."""
    from tests.agent.helpers import Chat, ports_for

    from app.ai.prompts import load_prompt
    from app.services.analysis import logic as L

    chat = Chat(ports_for(), name="Rahul")
    chat.open()
    for text in (
        "yes",
        "B.Com 2019, around 64%",
        "MBA in marketing, my company will pay",
        "Promotion",
        "EMI works",
        "Myself",
        "January",
        "Yes, call me",
        "After 7 pm",
    ):
        chat.say(text)  # fmt: skip
    lines = [
        L.Line(n, "student" if who == "student" else "agent", text)
        for n, (who, text) in enumerate(chat.transcript, start=1)
        if text
    ]
    data = L.AnalysisInput(lines, chat.ports.setup, dict(chat.ports.known), chat.state, "Rahul")
    prompt = load_prompt("conversation_analysis")
    result = gateway.generate_structured(
        L.AiConversationAnalysis, prompt.render(**L.prompt_values(data, "2026-11-24")),
        max_tokens=900, purpose="live_test", prompt_ref=prompt.ref,
    )  # fmt: skip
    checked = L.check(result.data, data)
    assert checked.method == "ai"
    assert not any(d.startswith("summary") for d in checked.dropped), checked.dropped
    assert checked.sentiment in ("positive", "neutral")
    assert checked.next_best_action in ("call_at_preferred_time", "call_now")
    assert [f.code for f, _ in checked.answers] in ([], ["funding_source"])
