"""Scoring version requests and responses (Step 9)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.schemas.common import ApiModel, Money
from app.models.enums import OverrideEffect, Tier
from app.services.catalogue_service import normalise_code as normalise_programme_code
from app.services.scoring_config_service import normalise_rule_code, normalise_version_label

Weight = Annotated[Decimal, Field(ge=0, le=1, decimal_places=3, description="0.25 = 25%")]
Score = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]
EngagementLimit = Annotated[Decimal, Field(ge=-100, le=100, decimal_places=2)]
RulePoints = Annotated[Decimal, Field(ge=-100, le=100, decimal_places=2)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _not_null(model: BaseModel, nullable: set[str]) -> None:
    empty = sorted(n for n in model.model_fields_set - nullable if getattr(model, n) is None)
    if empty:
        raise ValueError(f"these fields cannot be null: {', '.join(empty)}")


def _dump(model: BaseModel, **kwargs) -> dict[str, Any]:
    data = model.model_dump(**kwargs)
    return {k: (str(v) if hasattr(v, "value") else v) for k, v in data.items()}


class _ConfigValues(_In):
    weight_budget: Weight | None = None
    weight_authority: Weight | None = None
    weight_need: Weight | None = None
    weight_timeline: Weight | None = None
    engagement_min: EngagementLimit | None = None
    engagement_max: EngagementLimit | None = None
    hot_min: Score | None = None
    warm_min: Score | None = None
    nurture_min: Score | None = None
    score_band_size: int | None = Field(default=None, ge=1, le=50)
    notes: str | None = Field(default=None, max_length=2000)


class ScoringDraftIn(_ConfigValues):
    """New draft. With copy_from, every value (and the rules) start as in that version."""

    programme_code: str | None = Field(default=None, description="Empty = default for all")
    version_label: str | None = Field(default=None, description="Empty = next number, e.g. v2")
    copy_from: int | None = Field(default=None, description="Id of the version to copy")

    @field_validator("programme_code", mode="before")
    @classmethod
    def _programme(cls, value):
        if value is None or not str(value).strip():
            return None
        return normalise_programme_code(value)

    @field_validator("version_label", mode="before")
    @classmethod
    def _label(cls, value):
        return None if value is None else normalise_version_label(value)

    def values(self) -> dict[str, Any]:
        return self.model_dump(
            exclude_unset=True, exclude={"programme_code", "version_label", "copy_from"}
        )


class ScoringDraftUpdateIn(_ConfigValues):
    @model_validator(mode="after")
    def _required(self):
        _not_null(self, {"notes"})
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class _Condition(_In):
    @field_validator("condition", check_fields=False)
    @classmethod
    def _size(cls, value):
        if value is not None and len(str(value)) > 5000:
            raise ValueError("condition is too large (5000 characters at most)")
        return value

    @field_validator("description", mode="before", check_fields=False)
    @classmethod
    def _text(cls, value):
        return " ".join(value.split()) or None if isinstance(value, str) else value


class EngagementRuleIn(_Condition):
    code: str = Field(examples=["fast_reply"])
    description: str = Field(min_length=1, max_length=500)
    condition: dict[str, Any] = Field(
        examples=[{"metric": "reply_minutes", "op": "lte", "value": 60}]
    )
    points: RulePoints
    is_active: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, value):
        return normalise_rule_code(value)

    def values(self) -> dict[str, Any]:
        return self.model_dump(exclude={"code"})


class EngagementRuleUpdateIn(_Condition):
    description: str | None = Field(default=None, min_length=1, max_length=500)
    condition: dict[str, Any] | None = None
    points: RulePoints | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, set())
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class OverrideRuleIn(_Condition):
    code: str = Field(examples=["callback_request"])
    description: str = Field(min_length=1, max_length=500)
    condition: dict[str, Any]
    effect: OverrideEffect
    tier: Tier | None = Field(default=None, description="Needed unless effect is 'close'")
    priority: int = Field(default=100, ge=0, le=10000, description="Lower runs first")
    is_active: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, value):
        return normalise_rule_code(value)

    def values(self) -> dict[str, Any]:
        return _dump(self, exclude={"code"})


class OverrideRuleUpdateIn(_Condition):
    description: str | None = Field(default=None, min_length=1, max_length=500)
    condition: dict[str, Any] | None = None
    effect: OverrideEffect | None = None
    tier: Tier | None = None
    priority: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, {"tier"})
        return self

    def changes(self) -> dict[str, Any]:
        return _dump(self, exclude_unset=True)


class RollbackIn(_In):
    programme_code: str | None = Field(default=None, description="Empty = the default versions")

    @field_validator("programme_code", mode="before")
    @classmethod
    def _programme(cls, value):
        if value is None or not str(value).strip():
            return None
        return normalise_programme_code(value)


class EngagementRuleOut(ApiModel):
    id: int
    code: str
    description: str
    condition: dict[str, Any]
    points: Money
    is_active: bool


class OverrideRuleOut(ApiModel):
    id: int
    code: str
    description: str
    condition: dict[str, Any]
    effect: str
    tier: str | None
    priority: int
    is_active: bool


class ScoringConfigSummary(ApiModel):
    id: int
    version_label: str
    programme_code: str | None
    status: str
    weight_budget: Money
    weight_authority: Money
    weight_need: Money
    weight_timeline: Money
    hot_min: Money
    warm_min: Money
    nurture_min: Money
    created_at: datetime
    activated_at: datetime | None
    retired_at: datetime | None


class ScoringConfigOut(ScoringConfigSummary):
    engagement_min: Money
    engagement_max: Money
    score_band_size: int
    notes: str | None
    engagement_rules: list[EngagementRuleOut]
    override_rules: list[OverrideRuleOut]


class ValidationOut(BaseModel):
    ok: bool
    problems: list[str]
    warnings: list[str]


# ---------------------------------------------------------------------------------------
# Step 20: lead scores
# ---------------------------------------------------------------------------------------
class LeadScoreOut(ApiModel):
    """One row of a lead's score history (written when the score or tier changed)."""

    id: int
    lead_id: uuid.UUID
    config_id: int
    version_label: str | None = None
    trigger: str
    budget_score: Money | None
    authority_score: Money | None
    need_score: Money | None
    timeline_score: Money | None
    bant_score: Money | None
    engagement_adj: Money
    final_score: Money | None
    tier_calculated: str | None
    tier_final: str | None
    overrides_applied: list[str]
    breakdown: dict[str, Any]
    reason: str | None
    created_at: datetime


class ScoreNowOut(BaseModel):
    saved: bool = Field(description="false = score and tier unchanged, no new history row")
    current_score: float | None
    current_tier: str | None
    version: str | None
    reason: str
    breakdown: dict[str, Any] | None = Field(
        None, description="The calculation just made (also when nothing was saved)"
    )
    row: LeadScoreOut | None = None


class RescoreIn(_In):
    programme_code: str | None = Field(None, description="Only leads of this programme")

    @field_validator("programme_code")
    @classmethod
    def _code(cls, value: str | None) -> str | None:
        return normalise_programme_code(value) if value else None


class RescoreOut(BaseModel):
    leads: int
    scored: int
    failed: int
    tiers: dict[str, int]
