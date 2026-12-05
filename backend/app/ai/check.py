"""Connection check used by POST /api/v1/ai/check and scripts\\ai_check.ps1.

Sends one tiny chat request and/or one tiny embedding request and reports what happened.
Contains no student data: the chat prompt is the fixed connection_check template.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import urlsplit

from app.ai.errors import AIError
from app.ai.gateway import AIGateway
from app.ai.prompts import load_prompt
from app.ai.types import Usage
from app.core.config import Settings

CheckPart = Literal["chat", "embed", "both"]
EXPECTED_WORD = "OK"


@dataclass
class PartResult:
    ok: bool
    api: str | None = None
    model: str | None = None
    detail: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_inr: Decimal = Decimal("0")
    latency_ms: int = 0
    attempts: int = 0
    error_code: str | None = None

    @classmethod
    def from_usage(cls, usage: Usage, detail: str) -> PartResult:
        return cls(
            ok=True,
            api=usage.api,
            model=usage.model,
            detail=detail,
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            cost_inr=usage.cost_inr,
            latency_ms=usage.latency_ms,
            attempts=usage.attempts,
        )

    @classmethod
    def from_error(cls, error: AIError) -> PartResult:
        # Admin-only diagnostics: the detail names missing settings or the provider's reason
        # (personal data and secrets are already masked in it).
        detail = f"{error.message} ({error.detail})" if error.detail else error.message
        return cls(ok=False, detail=detail, error_code=error.code)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def endpoint_host(endpoint: str) -> str | None:
    return urlsplit(endpoint).hostname if endpoint else None


def status_summary(settings: Settings, gateway: AIGateway) -> dict[str, Any]:
    """Configuration overview, without secrets."""
    spent = gateway.budget.spent_today()
    return {
        "provider": settings.ai_provider,
        "endpoint_host": endpoint_host(settings.azure_ai_endpoint),
        "api_key_set": bool(settings.azure_ai_api_key.get_secret_value()),
        "chat_api": settings.ai_chat_api,
        "chat_deployment": settings.ai_chat_deployment or None,
        "embed_deployment": settings.ai_embed_deployment or None,
        "problems": settings.ai_config_problems(),
        "daily_budget_inr": settings.ai_daily_budget_inr,
        "spent_today_inr": spent,
    }


def check_chat(gateway: AIGateway) -> PartResult:
    prompt = load_prompt("connection_check")
    try:
        result = gateway.generate(
            prompt.render(word=EXPECTED_WORD),
            max_tokens=16,
            purpose="connection_check",
            prompt_ref=prompt.ref,
        )
    except AIError as error:
        return PartResult.from_error(error)
    reply = result.text.strip()
    detail = f"replied {reply[:40]!r}"
    if EXPECTED_WORD.lower() not in reply.lower():
        detail += " (answered, but not with the expected word)"
    return PartResult.from_usage(result.usage, detail)


def check_embed(gateway: AIGateway) -> PartResult:
    try:
        result = gateway.embed(["connection check"], purpose="connection_check")
    except AIError as error:
        return PartResult.from_error(error)
    return PartResult.from_usage(result.usage, f"{len(result.vectors[0])} dimensions")


def run_check(gateway: AIGateway, part: CheckPart = "both") -> dict[str, PartResult]:
    results: dict[str, PartResult] = {}
    if part in ("chat", "both"):
        results["chat"] = check_chat(gateway)
    if part in ("embed", "both"):
        results["embed"] = check_embed(gateway)
    return results
