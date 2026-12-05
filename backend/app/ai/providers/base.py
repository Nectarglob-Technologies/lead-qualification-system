"""What every provider must offer. The gateway only talks to these two interfaces."""

from __future__ import annotations

from typing import Protocol

from app.ai.types import ChatCall, ProviderEmbeddings, ProviderReply


class ChatProvider(Protocol):
    api: str  # fake | anthropic | openai
    model: str  # deployment name

    def chat(self, call: ChatCall, timeout: float) -> ProviderReply: ...


class EmbedProvider(Protocol):
    api: str
    model: str

    def embed(self, texts: list[str], dimensions: int, timeout: float) -> ProviderEmbeddings: ...
