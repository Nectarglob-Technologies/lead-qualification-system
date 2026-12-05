"""Qualification results: answers, eligibility, AI analysis and score history."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Numeric, Text, text
from sqlalchemy.dialects.postgresql import (
    ARRAY,  # text[] columns: supports @>, &&, ANY
    JSONB,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, identity_pk

if TYPE_CHECKING:
    from app.models.leads import Lead
    from app.models.qualification_config import AnswerOption, DataPoint, ScoringConfig


class QualificationAnswer(Base):
    """One answer for one data point. Older answers are kept (is_current = false)."""

    __tablename__ = "qualification_answer"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    data_point_id: Mapped[int] = mapped_column(ForeignKey("lq.data_point.id"))
    answer_option_id: Mapped[int | None] = mapped_column(ForeignKey("lq.answer_option.id"))
    value_text: Mapped[str | None]
    value_number: Mapped[Decimal | None] = mapped_column(Numeric())
    value_date: Mapped[date | None]
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))  # 0 to 1
    source: Mapped[str]  # AnswerSource
    source_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.message.id", ondelete="SET NULL")
    )
    source_call_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.call_record.id", ondelete="SET NULL")
    )
    is_current: Mapped[bool] = mapped_column(server_default=text("true"))
    captured_at: Mapped[datetime] = created_at()

    lead: Mapped[Lead] = relationship(back_populates="answers")
    data_point: Mapped[DataPoint] = relationship()
    answer_option: Mapped[AnswerOption | None] = relationship()


class EligibilityResult(Base):
    __tablename__ = "eligibility_result"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    programme_code: Mapped[str] = mapped_column(ForeignKey("lq.programme.code"))
    status: Mapped[str]  # EligibilityStatus
    checked_by: Mapped[str] = mapped_column(
        server_default=text("'rules_engine'")
    )  # EligibilityCheckedBy
    reasons: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    checked_at: Mapped[datetime] = created_at()

    lead: Mapped[Lead] = relationship(back_populates="eligibility_results")


class AiAnalysis(Base):
    """Output of one AI analysis run over a conversation or call."""

    __tablename__ = "ai_analysis"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.conversation.id", ondelete="SET NULL")
    )
    call_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.call_record.id", ondelete="SET NULL")
    )
    model: Mapped[str]
    extracted: Mapped[dict[str, Any]] = mapped_column(JSONB)
    summary: Mapped[str | None]
    sentiment: Mapped[str | None]  # Sentiment
    objections: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    next_best_action: Mapped[str | None]
    tokens_in: Mapped[int | None]
    tokens_out: Mapped[int | None]
    cost_inr: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    created_at: Mapped[datetime] = created_at()


class ScoreHistory(Base):
    """Every score calculated, with the config version and full breakdown."""

    __tablename__ = "score_history"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    config_id: Mapped[int] = mapped_column(ForeignKey("lq.scoring_config.id"))
    trigger: Mapped[str]  # ScoreTrigger
    budget_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    authority_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    need_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    timeline_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    bant_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    engagement_adj: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default=text("0"))
    final_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    tier_calculated: Mapped[str | None]  # LeadTier
    tier_final: Mapped[str | None]  # LeadTier
    overrides_applied: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    model_probability: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))  # later phase
    breakdown: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    reason: Mapped[str | None]  # e.g. "Confirmed EMI is fine"
    created_at: Mapped[datetime] = created_at()

    lead: Mapped[Lead] = relationship(back_populates="score_history")
    config: Mapped[ScoringConfig] = relationship()
