"""Staff requests and responses (Step 6). Responses never contain passwords, hashes or tokens."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.schemas.common import ApiModel
from app.models.enums import StaffRole
from app.services.staff_service import (
    MAX_CAPACITY,
    clean_text,
    normalise_languages,
    normalise_phone,
    normalise_programme_codes,
)

FullName = Annotated[str, Field(min_length=1, max_length=200)]
Email = Annotated[str, Field(min_length=3, max_length=254, examples=["priya@example.com"])]
Capacity = Annotated[int, Field(ge=0, le=MAX_CAPACITY, description="Most open leads at once")]


def _check_email(value: str) -> str:
    text = value.strip()
    local, _, domain = text.partition("@")
    if not local or "." not in domain or " " in text:
        raise ValueError("a valid email address is required")
    return text


class _StaffFields(BaseModel):
    """Validation shared by create and update."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("full_name", check_fields=False)
    @classmethod
    def _name(cls, value):
        if value is None:
            return value
        text = value.strip()
        if not text:
            raise ValueError("full name is required")
        return text

    @field_validator("email", check_fields=False)
    @classmethod
    def _email(cls, value):
        return value if value is None else _check_email(value)

    @field_validator("phone_e164", mode="before", check_fields=False)
    @classmethod
    def _phone(cls, value):
        return normalise_phone(value)

    @field_validator("languages", check_fields=False)
    @classmethod
    def _languages(cls, value):
        return value if value is None else normalise_languages(value)

    @field_validator("programme_codes", check_fields=False)
    @classmethod
    def _programmes(cls, value):
        return value if value is None else normalise_programme_codes(value)

    @field_validator("crm_user_id", mode="before", check_fields=False)
    @classmethod
    def _crm(cls, value):
        return clean_text(value)


class StaffCreateIn(_StaffFields):
    full_name: FullName
    email: Email
    password: str = Field(
        min_length=1, max_length=128, description="Initial password (password rules apply)"
    )
    role: StaffRole = StaffRole.COUNSELLOR
    phone_e164: str | None = Field(default=None, description="e.g. 9876543210 or +919876543210")
    languages: list[str] = Field(default_factory=lambda: ["en"], examples=[["en", "hi"]])
    programme_codes: list[str] = Field(
        default_factory=list, description="Programmes handled; empty = all", examples=[["NVU-OMBA"]]
    )
    max_open_leads: Capacity = 40
    crm_user_id: str | None = None
    is_available: bool = True

    def profile(self) -> dict:
        return self.model_dump(exclude={"full_name", "email", "password", "role"})


class StaffUpdateIn(_StaffFields):
    """Send only the fields to change. phone_e164 and crm_user_id can be set to null."""

    full_name: FullName | None = None
    email: Email | None = None
    role: StaffRole | None = None
    phone_e164: str | None = None
    languages: list[str] | None = None
    programme_codes: list[str] | None = None
    max_open_leads: Capacity | None = None
    crm_user_id: str | None = None
    is_available: bool | None = None

    @model_validator(mode="after")
    def _no_null_for_required_fields(self):
        nullable = {"phone_e164", "crm_user_id"}
        empty = sorted(
            name for name in self.model_fields_set - nullable if getattr(self, name) is None
        )
        if empty:
            raise ValueError(f"these fields cannot be null: {', '.join(empty)}")
        return self

    def changes(self) -> dict:
        data = self.model_dump(exclude_unset=True)
        if "role" in data:
            data["role"] = str(data["role"])
        return data


class AvailabilityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_available: bool


class ResetPasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_password: str = Field(min_length=1, max_length=128)


class StaffOut(ApiModel):
    id: uuid.UUID
    full_name: str
    email: str
    phone_e164: str | None
    role: str
    languages: list[str]
    programme_codes: list[str] = Field(description="Programmes handled; empty = all")
    max_open_leads: int
    crm_user_id: str | None
    is_available: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime
    open_leads: int = Field(default=0, description="Active assignments now")
    free_capacity: int = Field(default=0, description="max_open_leads - open_leads (not below 0)")


class DeactivateOut(BaseModel):
    staff: StaffOut
    leads_to_reassign: int = Field(
        description="Open leads still assigned to this person (reassignment comes with routing)"
    )
