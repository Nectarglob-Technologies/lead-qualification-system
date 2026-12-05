"""Shapes for the admin AI endpoints. No secrets are ever returned."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class AICheckIn(BaseModel):
    part: Literal["chat", "embed", "both"] = Field(
        default="both", description="Which deployment to test"
    )


class AIPartOut(BaseModel):
    ok: bool
    api: str | None = None
    model: str | None = Field(default=None, description="Foundry deployment name")
    detail: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_inr: Decimal = Decimal("0")
    latency_ms: int = 0
    attempts: int = 0
    error_code: str | None = None


class AICheckOut(BaseModel):
    provider: str
    ok: bool
    chat: AIPartOut | None = None
    embed: AIPartOut | None = None


class AIStatusOut(BaseModel):
    provider: str
    endpoint_host: str | None
    api_key_set: bool
    chat_api: str
    chat_deployment: str | None
    embed_deployment: str | None
    problems: list[str]
    daily_budget_inr: Decimal | None
    spent_today_inr: Decimal | None = Field(
        description="Today's spend (India date); empty if Memurai is unavailable"
    )
