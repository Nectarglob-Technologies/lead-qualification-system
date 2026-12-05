"""Data types shared by the AI gateway and its providers."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel

# Length of every embedding vector: must match lq.kb_chunk.embedding (vector(1536))
EMBEDDING_DIMENSIONS = 1536

Role = Literal["user", "assistant"]
T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class Message:
    """One turn of a conversation sent to the model. The system prompt is passed separately."""

    role: Role
    content: str


@dataclass(frozen=True)
class ChatCall:
    """Everything a provider needs for one chat call."""

    messages: list[Message]
    system: str | None = None
    max_tokens: int = 1024
    temperature: float | None = None
    json_output: bool = False  # ask the provider for JSON when it supports it


@dataclass(frozen=True)
class ProviderReply:
    """Raw chat answer from a provider."""

    text: str
    tokens_in: int
    tokens_out: int
    model: str  # deployment name (or "fake")
    stop_reason: str | None = None


@dataclass(frozen=True)
class ProviderEmbeddings:
    vectors: list[list[float]]
    tokens_in: int
    model: str


@dataclass(frozen=True)
class Usage:
    """What one gateway call cost. Later steps save this into lq.ai_analysis."""

    api: str  # fake | anthropic | openai
    model: str  # Foundry deployment name
    tokens_in: int = 0
    tokens_out: int = 0
    cost_inr: Decimal = Decimal("0")
    latency_ms: int = 0
    attempts: int = 1


@dataclass(frozen=True)
class TextResult:
    text: str
    usage: Usage
    stop_reason: str | None = None
    prompt: str | None = None  # "name@version" when a prompt template was used


@dataclass(frozen=True)
class StructuredResult(Generic[T]):  # noqa: UP046 - classic generic kept for readability
    data: T
    raw_text: str
    usage: Usage
    prompt: str | None = None


@dataclass(frozen=True)
class EmbedResult:
    vectors: list[list[float]]
    usage: Usage
    dimensions: int = EMBEDDING_DIMENSIONS
