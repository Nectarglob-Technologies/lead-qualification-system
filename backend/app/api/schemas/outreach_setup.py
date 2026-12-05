"""Templates, cadences and campaigns: requests and responses (Step 10)."""

from __future__ import annotations

import uuid
from datetime import datetime, time
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.schemas.common import ApiModel, Money
from app.models.enums import OutboundChannel
from app.services.outreach_setup_service import normalise_template_code
from app.services.qualification_service import normalise_language


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _tidy(value):
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return value


def _not_null(model: BaseModel, nullable: set[str]) -> None:
    empty = sorted(n for n in model.model_fields_set - nullable if getattr(model, n) is None)
    if empty:
        raise ValueError(f"these fields cannot be null: {', '.join(empty)}")


def _dump(model: BaseModel, **kwargs) -> dict[str, Any]:
    data = model.model_dump(**kwargs)
    return {k: (str(v) if hasattr(v, "value") else v) for k, v in data.items()}


# --- templates ----------------------------------------------------------------------------
class _TemplateText(_In):
    @field_validator(
        "subject", "body", "provider_template_name", "dlt_template_id", mode="before",
        check_fields=False,
    )  # fmt: skip
    @classmethod
    def _text(cls, value):
        return _tidy(value)


class TemplateCreateIn(_TemplateText):
    code: str = Field(examples=["reconnect_d0"])
    channel: OutboundChannel
    language: str = Field(default="en", examples=["hi"])
    subject: str | None = Field(default=None, max_length=200, description="Email only")
    body: str = Field(min_length=1, description="Use {{first_name}} style variables")
    provider_template_name: str | None = Field(default=None, max_length=200)
    dlt_template_id: str | None = Field(default=None, max_length=50)
    is_active: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, value):
        return normalise_template_code(value)

    @field_validator("language", mode="before")
    @classmethod
    def _language(cls, value):
        return normalise_language(value)

    def values(self) -> dict[str, Any]:
        return _dump(self)


class TemplateUpdateIn(_TemplateText):
    """Changing the subject or body of a submitted/approved template sets it back to draft."""

    subject: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, min_length=1)
    provider_template_name: str | None = Field(default=None, max_length=200)
    dlt_template_id: str | None = Field(default=None, max_length=50)
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, {"subject", "provider_template_name", "dlt_template_id"})
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class ApprovalIn(_In):
    provider_template_name: str | None = Field(default=None, max_length=200)
    dlt_template_id: str | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=500)


class TemplateOut(ApiModel):
    id: int
    code: str
    channel: str
    language: str
    subject: str | None
    body: str
    variables: list[str]
    provider_template_name: str | None
    dlt_template_id: str | None
    approval_status: str
    is_active: bool
    created_at: datetime


# --- cadences -----------------------------------------------------------------------------
class CadenceCreateIn(_In):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("name", "description", mode="before")
    @classmethod
    def _text(cls, value):
        return _tidy(value)


class CadenceUpdateIn(CadenceCreateIn):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, {"description"})
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class CadenceStepIn(_In):
    day_offset: int = Field(ge=0, le=365, description="Days after the lead is enrolled")
    channel: OutboundChannel
    template_code: str
    window_start: time = time(10, 0)
    window_end: time = time(19, 0)
    max_attempts: int = Field(default=1, ge=1, le=5)
    retry_gap_minutes: int = Field(default=240, ge=0, le=1440)
    condition: dict[str, Any] = Field(
        default_factory=dict, examples=[{"requires": "whatsapp_available"}]
    )

    @field_validator("template_code", mode="before")
    @classmethod
    def _code(cls, value):
        return normalise_template_code(value)

    def values(self) -> dict[str, Any]:
        return _dump(self)


class CadenceStepsIn(_In):
    steps: list[CadenceStepIn] = Field(min_length=1, max_length=30)


class CadenceStepOut(ApiModel):
    id: int
    step_no: int
    day_offset: int
    channel: str
    template_code: str
    window_start: time
    window_end: time
    max_attempts: int
    retry_gap_minutes: int
    condition: dict[str, Any]
    template_languages: dict[str, str] = Field(
        default_factory=dict, description="language -> approval status of this step's template"
    )


class CadenceOut(ApiModel):
    id: int
    name: str
    description: str | None
    is_default: bool
    is_active: bool
    created_at: datetime
    steps: list[CadenceStepOut]


# --- campaigns ----------------------------------------------------------------------------
class _CampaignFields(_In):
    @field_validator("name", "description", mode="before", check_fields=False)
    @classmethod
    def _text(cls, value):
        return _tidy(value)

    @field_validator("segment_filter", check_fields=False)
    @classmethod
    def _segment(cls, value):
        if value is not None and len(str(value)) > 5000:
            raise ValueError("segment_filter is too large (5000 characters at most)")
        return value


class CampaignCreateIn(_CampaignFields):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    cadence_id: int | None = Field(default=None, description="Empty = the default cadence")
    segment_filter: dict[str, Any] = Field(
        default_factory=dict,
        description="Which leads (used when the campaign is launched, Step 22)",
        examples=[{"course_enquired": ["mba"], "lead_source": ["facebook"]}],
    )
    is_pilot: bool = False
    control_group_pct: Decimal = Field(default=Decimal(0), ge=0, le=50, decimal_places=2)
    daily_lead_limit: int | None = Field(default=None, ge=1, le=100000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    def values(self) -> dict[str, Any]:
        return self.model_dump()


class CampaignUpdateIn(_CampaignFields):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    cadence_id: int | None = None
    segment_filter: dict[str, Any] | None = None
    is_pilot: bool | None = None
    control_group_pct: Decimal | None = Field(default=None, ge=0, le=50, decimal_places=2)
    daily_lead_limit: int | None = Field(default=None, ge=1, le=100000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, {"description", "daily_lead_limit", "starts_at", "ends_at"})
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class CampaignOut(ApiModel):
    id: int
    name: str
    description: str | None
    cadence_id: int
    segment_filter: dict[str, Any]
    is_pilot: bool
    control_group_pct: Money
    daily_lead_limit: int | None
    status: str
    starts_at: datetime | None
    ends_at: datetime | None
    created_at: datetime


# ---------------------------------------------------------------------------------------
# Step 22: running campaigns
# ---------------------------------------------------------------------------------------
class CampaignStatsOut(ApiModel):
    enrolled: int = Field(description="Leads being contacted (control group not included)")
    control_group: int = Field(description="Leads set aside and never contacted")
    active: int
    completed: int
    stopped: int
    replied: int
    stop_reasons: dict[str, int]
    messages: dict[str, int] = Field(description="Sends to these leads by delivery status")
    tiers: dict[str, int] = Field(description="Contacted leads by current tier")


class EnrollmentOut(ApiModel):
    id: int
    lead_id: uuid.UUID
    lead_name: str | None
    lead_tier: str | None
    current_step: int
    status: str
    stop_reason: str | None
    enrolled_at: datetime
    next_step_at: datetime | None
    completed_at: datetime | None


class CampaignDetailOut(ApiModel):
    campaign: CampaignOut
    stats: CampaignStatsOut
    launch_problems: list[str] = Field(description="For a draft: what still blocks the launch")
    enrollments: list[EnrollmentOut]
