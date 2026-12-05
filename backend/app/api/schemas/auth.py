"""Login and profile shapes. Password hashes and lockout data are never returned."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.api.schemas.common import ApiModel


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254, examples=["anjali@example.com"])
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class MeOut(ApiModel):
    id: uuid.UUID
    full_name: str
    email: str
    role: str
    languages: list[str]
    programme_codes: list[str]
    is_active: bool
    is_available: bool = True  # on shift (Part 3: My leads)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    expires_in: int = Field(description="Seconds until the token expires")
    user: MeOut
