"""Qualification rulebook: data points, answer points, questions, scoring versions and rules."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Numeric, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, identity_pk, updated_at


class DataPoint(Base):
    """One piece of information the agent collects (e.g. fee_fit, decision_maker)."""

    __tablename__ = "data_point"

    id: Mapped[int] = identity_pk()
    code: Mapped[str] = mapped_column(unique=True)
    label: Mapped[str]
    dimension: Mapped[str]  # Dimension
    parameter_code: Mapped[str | None]  # B1, A2, N3 ...
    value_type: Mapped[str]  # ValueType
    max_points: Mapped[Decimal] = mapped_column(Numeric(6, 2), server_default=text("0"))
    is_required: Mapped[bool] = mapped_column(server_default=text("false"))
    extraction_hint: Mapped[str | None]  # instruction for the AI extractor
    sort_order: Mapped[int] = mapped_column(server_default=text("100"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    answer_options: Mapped[list[AnswerOption]] = relationship(
        back_populates="data_point",
        order_by="AnswerOption.sort_order",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    questions: Mapped[list[Question]] = relationship(
        back_populates="data_point", cascade="all, delete-orphan", passive_deletes=True
    )


class AnswerOption(Base):
    __tablename__ = "answer_option"

    id: Mapped[int] = identity_pk()
    data_point_id: Mapped[int] = mapped_column(ForeignKey("lq.data_point.id", ondelete="CASCADE"))
    code: Mapped[str]
    label: Mapped[str]
    points: Mapped[Decimal] = mapped_column(Numeric(6, 2), server_default=text("0"))
    is_disqualifier: Mapped[bool] = mapped_column(server_default=text("false"))
    sort_order: Mapped[int] = mapped_column(server_default=text("100"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))

    data_point: Mapped[DataPoint] = relationship(back_populates="answer_options")


class Question(Base):
    __tablename__ = "question"

    id: Mapped[int] = identity_pk()
    data_point_id: Mapped[int] = mapped_column(ForeignKey("lq.data_point.id", ondelete="CASCADE"))
    language: Mapped[str] = mapped_column(server_default=text("'en'"))
    channel: Mapped[str] = mapped_column(server_default=text("'any'"))  # QuestionChannel
    question_text: Mapped[str]
    quick_replies: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))

    data_point: Mapped[DataPoint] = relationship(back_populates="questions")


class ProgrammeDataPoint(Base):
    """Per-programme differences (e.g. Executive MBA requires managerial experience)."""

    __tablename__ = "programme_data_point"

    programme_code: Mapped[str] = mapped_column(
        ForeignKey("lq.programme.code", ondelete="CASCADE"), primary_key=True
    )
    data_point_id: Mapped[int] = mapped_column(
        ForeignKey("lq.data_point.id", ondelete="CASCADE"), primary_key=True
    )
    is_required: Mapped[bool | None]  # NULL = use the data point default
    max_points_override: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    is_excluded: Mapped[bool] = mapped_column(server_default=text("false"))


class ScoringConfig(Base):
    """A version of the scoring settings (weights, engagement limits, tier cut-offs)."""

    __tablename__ = "scoring_config"

    id: Mapped[int] = identity_pk()
    version_label: Mapped[str]  # v1, v2 ...
    programme_code: Mapped[str | None] = mapped_column(
        ForeignKey("lq.programme.code")
    )  # NULL = default for all programmes
    status: Mapped[str] = mapped_column(server_default=text("'draft'"))  # ConfigStatus
    weight_budget: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    weight_authority: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    weight_need: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    weight_timeline: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    engagement_min: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default=text("-15"))
    engagement_max: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default=text("10"))
    hot_min: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default=text("75"))
    warm_min: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default=text("50"))
    nurture_min: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default=text("25"))
    score_band_size: Mapped[int] = mapped_column(server_default=text("5"))
    notes: Mapped[str | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    created_at: Mapped[datetime] = created_at()
    activated_at: Mapped[datetime | None]
    retired_at: Mapped[datetime | None]

    engagement_rules: Mapped[list[EngagementRule]] = relationship(
        back_populates="config", cascade="all, delete-orphan", passive_deletes=True
    )
    override_rules: Mapped[list[OverrideRule]] = relationship(
        back_populates="config",
        order_by="OverrideRule.priority",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def weights(self) -> dict[str, Decimal]:
        return {
            "budget": self.weight_budget,
            "authority": self.weight_authority,
            "need": self.weight_need,
            "timeline": self.weight_timeline,
        }


class EngagementRule(Base):
    __tablename__ = "engagement_rule"

    id: Mapped[int] = identity_pk()
    config_id: Mapped[int] = mapped_column(ForeignKey("lq.scoring_config.id", ondelete="CASCADE"))
    code: Mapped[str]
    description: Mapped[str]
    condition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    points: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))

    config: Mapped[ScoringConfig] = relationship(back_populates="engagement_rules")


class OverrideRule(Base):
    __tablename__ = "override_rule"

    id: Mapped[int] = identity_pk()
    config_id: Mapped[int] = mapped_column(ForeignKey("lq.scoring_config.id", ondelete="CASCADE"))
    code: Mapped[str]
    description: Mapped[str]
    condition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    effect: Mapped[str]  # OverrideEffect
    tier: Mapped[str | None]  # Tier
    priority: Mapped[int] = mapped_column(server_default=text("100"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))

    config: Mapped[ScoringConfig] = relationship(back_populates="override_rules")
