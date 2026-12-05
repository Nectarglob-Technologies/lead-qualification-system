"""The models read the starting configuration loaded by sql/02_lead_qualification_seed.sql."""

from __future__ import annotations

from decimal import Decimal

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import func, select  # noqa: E402

from app.models import (  # noqa: E402
    Cadence,
    DataPoint,
    MessageTemplate,
    Question,
    ScoringConfig,
)
from app.models.enums import ConfigStatus, Dimension  # noqa: E402

pytestmark = pytest.mark.integration


def active_default_config(session) -> ScoringConfig:
    return session.scalars(
        select(ScoringConfig).where(
            ScoringConfig.status == ConfigStatus.ACTIVE, ScoringConfig.programme_code.is_(None)
        )
    ).one()


def test_active_scoring_config_v1(db_session):
    config = active_default_config(db_session)
    assert config.version_label == "v1"
    assert config.weights == {
        "budget": Decimal("0.250"),
        "authority": Decimal("0.150"),
        "need": Decimal("0.350"),
        "timeline": Decimal("0.250"),
    }
    assert (config.hot_min, config.warm_min, config.nurture_min) == (75, 50, 25)
    assert len(config.engagement_rules) == 6
    assert [r.code for r in config.override_rules][:2] == ["opt_out", "callback_request"]
    assert len(config.override_rules) == 5


def test_data_points_and_points(db_session):
    points = db_session.scalars(select(DataPoint).order_by(DataPoint.sort_order)).all()
    assert len(points) == 13
    by_code = {dp.code: dp for dp in points}

    fee_fit = by_code["fee_fit"]
    assert fee_fit.dimension == Dimension.BUDGET
    assert fee_fit.parameter_code == "B1"
    assert {o.code: o.points for o in fee_fit.answer_options} == {
        "full_fee": 70,
        "emi": 60,
        "loan": 35,
        "not_answered": 20,
        "cannot_afford": 0,
    }
    assert [o.code for o in fee_fit.answer_options][0] == "full_fee"  # ordered by sort_order

    # Each BANT dimension can reach exactly 100 points
    for dimension in ("budget", "authority", "need", "timeline"):
        best = sum(
            max(o.points for o in dp.answer_options) for dp in points if dp.dimension == dimension
        )
        assert best == 100, dimension


def test_questions_exist_in_english_and_hindi(db_session):
    languages = set(db_session.scalars(select(Question.language).distinct()))
    assert {"en", "hi"} <= languages
    decision = db_session.scalars(select(DataPoint).where(DataPoint.code == "decision_maker")).one()
    assert {q.language for q in decision.questions} >= {"en", "hi"}
    assert isinstance(decision.questions[0].quick_replies, list)


def test_default_cadence_has_five_ordered_steps(db_session):
    cadence = db_session.scalars(select(Cadence).where(Cadence.is_default)).one()
    assert [(s.step_no, s.day_offset, s.channel) for s in cadence.steps] == [
        (1, 0, "whatsapp"),
        (2, 1, "whatsapp"),
        (3, 2, "voice"),
        (4, 5, "email"),
        (5, 7, "sms"),
    ]
    assert cadence.steps[2].max_attempts == 2


def test_templates_loaded(db_session):
    assert db_session.scalar(select(func.count(MessageTemplate.id))) >= 5
