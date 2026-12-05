"""Rules for Steps 8-10 without a database: conditions, weights, templates, steps, shapes."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("pgvector")

from pydantic import ValidationError  # noqa: E402

from app.api.schemas import outreach_setup as osch  # noqa: E402
from app.api.schemas import qualification as qsch  # noqa: E402
from app.api.schemas import scoring as ssch  # noqa: E402
from app.services import outreach_setup_service as o  # noqa: E402
from app.services import qualification_service as q  # noqa: E402
from app.services.rule_conditions import condition_problems  # noqa: E402
from app.services.scoring_config_service import value_problems  # noqa: E402

SEED_CONDITIONS = [
    {"metric": "reply_minutes", "op": "lte", "value": 60},
    {
        "any": [
            {"metric": "student_questions", "op": "gte", "value": 1},
            {"metric": "call_seconds", "op": "gt", "value": 180},
        ]
    },
    {
        "any": [
            {"field": "sentiment", "op": "eq", "value": "negative"},
            {"field": "unresolved_objection", "op": "eq", "value": True},
        ]
    },
    {"metric": "days_since_last_inbound", "op": "gte", "value": 7, "lt": 14},
    {
        "all": [
            {"field": "eligible", "op": "eq", "value": True},
            {"field": "next_step_request", "op": "eq", "value": "callback_or_application"},
        ]
    },
    {"field": "start_intake", "op": "eq", "value": "over_12_months"},
]


@pytest.mark.parametrize("condition", SEED_CONDITIONS)
def test_seed_conditions_are_well_formed(condition):
    assert condition_problems(condition) == []


@pytest.mark.parametrize(
    "bad",
    [
        {},
        [],
        {"metric": "Reply", "op": "eq", "value": 1},
        {"metric": "reply", "op": "like", "value": 1},
        {"metric": "reply", "op": "gt", "value": "fast"},
        {"metric": "reply", "op": "gt", "value": True},
        {"metric": "a1", "field": "b1", "op": "eq", "value": 1},
        {"any": []},
        {"any": [{"metric": "reply", "op": "eq"}]},
        {"all": [{"metric": "reply", "op": "eq", "value": 1}], "extra": 1},
        {"metric": "reply", "op": "in", "value": []},
        {"metric": "reply", "op": "eq", "value": 1, "colour": "red"},
        {"metric": "reply", "op": "gte", "value": 1, "lt": "soon"},
    ],
)
def test_bad_conditions_are_explained(bad):
    assert condition_problems(bad)


def test_condition_messages_say_where():
    assert condition_problems({"any": [{"metric": "aa", "op": "eq"}]}) == [
        "condition.any[0] needs a 'value'"
    ]


BASE = dict(
    weight_budget=D("0.25"),
    weight_authority=D("0.15"),
    weight_need=D("0.35"),
    weight_timeline=D("0.25"),
    engagement_min=D(-15),
    engagement_max=D(10),
    hot_min=D(75),
    warm_min=D(50),
    nurture_min=D(25),
)


def test_scoring_values():
    assert value_problems(BASE) == []
    assert "95%" in value_problems({**BASE, "weight_need": D("0.30")})[0]
    assert value_problems({**BASE, "warm_min": D(80)})
    assert value_problems({**BASE, "hot_min": D(101)})
    assert value_problems({**BASE, "engagement_min": D(5)})


def test_save_check_matches_what_the_senders_fill():
    assert o.template_variables(
        "Hi {{first_name}}", "{{chat_link}}", allowed=o.allowed_variables("email")
    ) == ["first_name", "chat_link"]
    for channel, bad in (("email", "{{wa_link}}"), ("whatsapp", "{{course}}")):
        with pytest.raises(ValueError, match="you can use"):
            o.template_variables(bad, allowed=o.allowed_variables(channel))
    assert "wa_link" in o.allowed_variables("sms")  # not built yet: the general list


def test_template_variables():
    assert o.template_variables("Hi {{first_name}}, {{ course }} {{first_name}}", None) == [
        "first_name",
        "course",
    ]
    for bad in ("{{frist_name}}", "{{First}}", "{{first_name}", "{{ }}"):
        with pytest.raises(ValueError):
            o.template_variables(bad)


def test_template_channel_rules():
    assert o.template_problems("email", None, "x") == ["an email template needs a subject"]
    assert len(o.template_problems("sms", "subject", "x" * 1001)) == 2
    assert o.template_problems("whatsapp", None, "x" * 1024) == []


def test_step_conditions():
    assert (
        o.step_condition_problems({"requires": "phone_valid", "skip_if": "crm_unreachable_3x"})
        == []
    )
    assert o.step_condition_problems({"requires": "fax"})
    assert o.step_condition_problems({"when": "now"})
    assert o.step_condition_problems("x")


def test_qualification_field_rules():
    assert q.normalise_option_code("12th") == "12th"
    assert q.normalise_language("Hinglish") == "hinglish"
    assert q.normalise_parameter_code("b1") == "B1"
    assert q.normalise_quick_replies([" Khud ", "Khud", "Family  ke saath"]) == [
        "Khud",
        "Family ke saath",
    ]
    for bad in (["x" * 41], [""], [str(i) for i in range(11)]):
        with pytest.raises(ValueError):
            q.normalise_quick_replies(bad)


def test_request_shapes_are_tidied():
    question = qsch.QuestionCreateIn(
        language="HI", question_text=" Kya ... ", quick_replies=["Khud"]
    )
    assert question.values()["language"] == "hi" and question.values()["channel"] == "any"
    point = qsch.DataPointCreateIn(
        code="Fee_Fit2",
        label=" Fee ",
        dimension="budget",
        value_type="choice",
        max_points=70,
        parameter_code="b1",
    )
    assert point.code == "fee_fit2" and point.values()["dimension"] == "budget"
    template = osch.TemplateCreateIn(
        code="Reconnect_D0", channel="whatsapp", language="EN", body=" Hi {{first_name}} "
    )
    assert (template.code, template.language, template.body) == (
        "reconnect_d0",
        "en",
        "Hi {{first_name}}",
    )
    assert ssch.ScoringDraftIn(copy_from=1, weight_need=0.3).values() == {"weight_need": D("0.3")}


@pytest.mark.parametrize(
    ("cls", "bad"),
    [
        (
            qsch.DataPointCreateIn,
            {"code": "x", "label": "L", "dimension": "budget", "value_type": "choice"},
        ),
        (qsch.DataPointUpdateIn, {"label": None}),
        (qsch.QuestionCreateIn, {"language": "hindi", "question_text": "q"}),
        (qsch.AnswerOptionCreateIn, {"code": "A B", "label": "x"}),
        (ssch.ScoringDraftIn, {"weight_budget": 1.5}),
        (ssch.ScoringDraftUpdateIn, {"hot_min": None}),
        (
            ssch.OverrideRuleIn,
            {"code": "ab", "description": "d", "condition": {"a": 1}, "effect": "boost"},
        ),
        (osch.TemplateCreateIn, {"code": "ab", "channel": "fax", "body": "x"}),
        (osch.CadenceStepIn, {"day_offset": -1, "channel": "sms", "template_code": "ab"}),
        (osch.CampaignCreateIn, {"name": "c", "control_group_pct": 60}),
        (osch.CampaignUpdateIn, {"name": None}),
    ],
)
def test_request_shapes_reject(cls, bad):
    with pytest.raises(ValidationError):
        cls(**bad)
