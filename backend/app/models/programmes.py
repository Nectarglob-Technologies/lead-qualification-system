"""Programme catalogue: programmes, eligibility rules, offers and intakes (master data)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Numeric, Text, text
from sqlalchemy.dialects.postgresql import (
    ARRAY,  # text[] columns: supports @>, &&, ANY
    JSONB,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, identity_pk, updated_at


class Programme(Base):
    __tablename__ = "programme"

    code: Mapped[str] = mapped_column(primary_key=True)  # e.g. NVU-OMBA
    name: Mapped[str]
    university: Mapped[str | None]
    level: Mapped[str | None]  # ProgrammeLevel
    mode: Mapped[str | None]  # ProgrammeMode
    specialisations: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    duration_months: Mapped[int | None]
    total_fee_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    emi_from_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    aliases: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )  # names used in CRM leads, e.g. "online mba"
    description: Mapped[str | None]
    accreditations: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    brochure_url: Mapped[str | None]
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    eligibility_rule: Mapped[ProgrammeEligibilityRule | None] = relationship(
        back_populates="programme",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    intakes: Mapped[list[Intake]] = relationship(
        back_populates="programme", order_by="Intake.starts_on"
    )
    offers: Mapped[list[Offer]] = relationship(back_populates="programme")


class ProgrammeEligibilityRule(Base):
    __tablename__ = "programme_eligibility_rule"

    id: Mapped[int] = identity_pk()
    programme_code: Mapped[str] = mapped_column(
        ForeignKey("lq.programme.code", ondelete="CASCADE"), unique=True
    )
    min_qualification: Mapped[str | None]  # Qualification
    min_graduation_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    min_work_experience_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    min_age: Mapped[int | None]
    other_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    notes: Mapped[str | None]
    updated_at: Mapped[datetime] = updated_at()

    programme: Mapped[Programme] = relationship(back_populates="eligibility_rule")


class Offer(Base):
    __tablename__ = "offer"

    id: Mapped[int] = identity_pk()
    code: Mapped[str] = mapped_column(unique=True)
    programme_code: Mapped[str | None] = mapped_column(
        ForeignKey("lq.programme.code", ondelete="CASCADE")
    )  # NULL = all programmes
    title: Mapped[str]
    description: Mapped[str | None]
    terms: Mapped[str | None]
    valid_from: Mapped[date | None]
    valid_to: Mapped[date | None]
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = created_at()

    programme: Mapped[Programme | None] = relationship(back_populates="offers")


class Intake(Base):
    __tablename__ = "intake"

    id: Mapped[int] = identity_pk()
    programme_code: Mapped[str | None] = mapped_column(
        ForeignKey("lq.programme.code")
    )  # NULL = all programmes
    name: Mapped[str]  # e.g. January 2027
    starts_on: Mapped[date]
    application_deadline: Mapped[date | None]
    is_open: Mapped[bool] = mapped_column(server_default=text("true"))

    programme: Mapped[Programme | None] = relationship(back_populates="intakes")
