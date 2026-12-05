"""The AI model gateway: the only way the rest of the project talks to AI models.

    gateway = build_gateway(settings)

    gateway.generate("Summarise this reply: ...", purpose="summary").text

    result = gateway.generate_structured(
        LeadAnswers, [Message("user", reply_text)], system="Extract ...", purpose="extraction"
    )
    result.data          # a validated LeadAnswers object
    result.usage         # tokens, INR cost, latency, attempts (saved later in lq.ai_analysis)

    gateway.embed(["chunk 1", "chunk 2"], purpose="kb").vectors   # 1536 numbers each

Every call: checks the daily cap, retries temporary errors (429, 5xx, timeouts) with backoff,
turns every failure into an AIError, counts tokens and cost, and logs one line WITHOUT the
prompt or the reply.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Sequence
from decimal import Decimal

from pydantic import BaseModel

from app.ai.cost import DailyBudget, cost_inr
from app.ai.errors import AIError, classify_exception
from app.ai.providers import ChatProvider, EmbedProvider, chat_provider_for, embed_provider_for
from app.ai.structured import parse_structured, repair_message, schema_instructions
from app.ai.types import (
    EMBEDDING_DIMENSIONS,
    ChatCall,
    EmbedResult,
    Message,
    ProviderReply,
    StructuredResult,
    TextResult,
    Usage,
)
from app.core.config import Settings

logger = logging.getLogger("app.ai")

BACKOFF_BASE_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 20.0
EMBED_BATCH_SIZE = 256  # texts per embeddings request (Azure accepts up to 2048)


class AIGateway:
    def __init__(
        self,
        settings: Settings,
        *,
        chat_provider: ChatProvider | None = None,
        embed_provider: EmbedProvider | None = None,
        budget: DailyBudget | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self.settings = settings
        self._chat = chat_provider
        self._embed = embed_provider
        self.budget = budget or DailyBudget(settings.ai_daily_budget_inr)
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter

    # -- providers (created on first use, so a missing setting fails the call, not startup) --
    @property
    def chat_provider(self) -> ChatProvider:
        if self._chat is None:
            self._chat = chat_provider_for(self.settings)
        return self._chat

    @property
    def embed_provider(self) -> EmbedProvider:
        if self._embed is None:
            self._embed = embed_provider_for(self.settings)
        return self._embed

    # -- public API ------------------------------------------------------------------------
    def generate(
        self,
        messages: str | Sequence[Message],
        *,
        system: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        purpose: str = "general",
        prompt_ref: str | None = None,
    ) -> TextResult:
        call = self._chat_call(messages, system, max_tokens, temperature, json_output=False)
        reply, usage = self._run_chat(call, purpose)
        return TextResult(reply.text, usage, reply.stop_reason, prompt_ref)

    def generate_structured[T: BaseModel](
        self,
        schema: type[T],
        messages: str | Sequence[Message],
        *,
        system: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        purpose: str = "general",
        prompt_ref: str | None = None,
    ) -> StructuredResult[T]:
        instructions = schema_instructions(schema)
        full_system = f"{system.rstrip()}\n\n{instructions}" if system else instructions
        call = self._chat_call(messages, full_system, max_tokens, temperature, json_output=True)
        reply, usage = self._run_chat(call, purpose)
        try:
            return StructuredResult(
                parse_structured(reply.text, schema), reply.text, usage, prompt_ref
            )
        except ValueError as first_problem:
            logger.info(
                "AI %s: answer did not match %s, asking once more", purpose, schema.__name__
            )
            retry_call = ChatCall(
                messages=[
                    *call.messages,
                    Message("assistant", reply.text or "(empty)"),
                    Message("user", repair_message(str(first_problem))),
                ],
                system=call.system,
                max_tokens=call.max_tokens,
                temperature=call.temperature,
                json_output=True,
            )
            second, second_usage = self._run_chat(retry_call, purpose)
            total = _add_usage(usage, second_usage)
            try:
                data = parse_structured(second.text, schema)
            except ValueError as problem:
                error = AIError("invalid_output", f"{schema.__name__}: {problem}")
                logger.warning("AI %s failed kind=invalid_output detail=%s", purpose, error.detail)
                raise error from problem
            return StructuredResult(data, second.text, total, prompt_ref)

    def embed(self, texts: str | Sequence[str], *, purpose: str = "general") -> EmbedResult:
        items = [texts] if isinstance(texts, str) else list(texts)
        if not items or any(not isinstance(t, str) or not t.strip() for t in items):
            raise ValueError("embed() needs one or more non-empty texts")
        provider = self.embed_provider
        self.budget.check()
        started = self._clock()
        vectors: list[list[float]] = []
        tokens = attempts = 0
        for start in range(0, len(items), EMBED_BATCH_SIZE):
            batch = items[start : start + EMBED_BATCH_SIZE]
            result, tries = self._with_retries(
                lambda b=batch: provider.embed(
                    b, EMBEDDING_DIMENSIONS, self.settings.ai_timeout_seconds
                ),
                "embed",
                purpose,
            )
            vectors += result.vectors
            tokens += result.tokens_in
            attempts += tries
        cost = self._cost(provider.api, tokens, 0, self.settings.ai_price_embed_inr, Decimal(0))
        usage = Usage(
            api=provider.api,
            model=provider.model,
            tokens_in=tokens,
            cost_inr=cost,
            latency_ms=self._elapsed_ms(started),
            attempts=attempts,
        )
        self.budget.add(cost)
        self._log_ok("embed", purpose, usage, extra=f" texts={len(items)}")
        return EmbedResult(vectors, usage)

    # -- internals -------------------------------------------------------------------------
    def _chat_call(self, messages, system, max_tokens, temperature, json_output) -> ChatCall:
        items = [Message("user", messages)] if isinstance(messages, str) else list(messages)
        if not items:
            raise ValueError("generate() needs at least one message")
        return ChatCall(
            messages=items,
            system=system,
            max_tokens=max_tokens or self.settings.ai_max_output_tokens,
            temperature=temperature,
            json_output=json_output,
        )

    def _run_chat(self, call: ChatCall, purpose: str) -> tuple[ProviderReply, Usage]:
        provider = self.chat_provider
        self.budget.check()
        started = self._clock()
        reply, attempts = self._with_retries(
            lambda: provider.chat(call, self.settings.ai_timeout_seconds), "chat", purpose
        )
        cost = self._cost(
            provider.api,
            reply.tokens_in,
            reply.tokens_out,
            self.settings.ai_price_chat_input_inr,
            self.settings.ai_price_chat_output_inr,
        )
        usage = Usage(
            api=provider.api,
            model=reply.model or provider.model,
            tokens_in=reply.tokens_in,
            tokens_out=reply.tokens_out,
            cost_inr=cost,
            latency_ms=self._elapsed_ms(started),
            attempts=attempts,
        )
        self.budget.add(cost)
        self._log_ok("chat", purpose, usage, extra=f" stop={reply.stop_reason}")
        return reply, usage

    def _with_retries[R](self, action: Callable[[], R], kind: str, purpose: str) -> tuple[R, int]:
        max_attempts = self.settings.ai_max_retries + 1
        attempt = 0
        while True:
            attempt += 1
            try:
                return action(), attempt
            except Exception as exc:  # noqa: BLE001 - providers raise AIError; be safe anyway
                error = classify_exception(exc)
                if error.retryable and attempt < max_attempts:
                    delay = self._delay(attempt, error.retry_after)
                    logger.warning(
                        "AI %s %s: %s (attempt %d of %d), retrying in %.1fs",
                        kind,
                        purpose,
                        error.kind,
                        attempt,
                        max_attempts,
                        delay,
                    )
                    self._sleep(delay)
                    continue
                logger.warning(
                    "AI %s failed purpose=%s kind=%s status=%s attempts=%d detail=%s",
                    kind,
                    purpose,
                    error.kind,
                    error.provider_status,
                    attempt,
                    error.detail,
                )
                if error is exc:
                    raise
                raise error from exc

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            return min(max(retry_after, 0.0), BACKOFF_MAX_SECONDS)
        base = BACKOFF_BASE_SECONDS * 2 ** (attempt - 1)
        return min(base * (0.5 + self._jitter()), BACKOFF_MAX_SECONDS)

    @staticmethod
    def _cost(api: str, tokens_in: int, tokens_out: int, price_in, price_out) -> Decimal:
        if api == "fake":
            return Decimal("0.0000")
        return cost_inr(tokens_in, tokens_out, price_in, price_out)

    def _elapsed_ms(self, started: float) -> int:
        return int((self._clock() - started) * 1000)

    @staticmethod
    def _log_ok(kind: str, purpose: str, usage: Usage, extra: str = "") -> None:
        logger.info(
            "AI %s ok purpose=%s api=%s model=%s ms=%d tokens_in=%d tokens_out=%d "
            "cost_inr=%s attempts=%d%s",
            kind,
            purpose,
            usage.api,
            usage.model,
            usage.latency_ms,
            usage.tokens_in,
            usage.tokens_out,
            usage.cost_inr,
            usage.attempts,
            extra,
        )


def _add_usage(first: Usage, second: Usage) -> Usage:
    return Usage(
        api=first.api,
        model=first.model,
        tokens_in=first.tokens_in + second.tokens_in,
        tokens_out=first.tokens_out + second.tokens_out,
        cost_inr=first.cost_inr + second.cost_inr,
        latency_ms=first.latency_ms + second.latency_ms,
        attempts=first.attempts + second.attempts,
    )


def build_gateway(settings: Settings) -> AIGateway:
    """Gateway with providers chosen by AI_PROVIDER (fake or foundry)."""
    return AIGateway(settings)
