"""Provider selection from settings (AI_PROVIDER)."""

from __future__ import annotations

from app.ai.errors import AIError
from app.ai.providers.base import ChatProvider, EmbedProvider
from app.ai.providers.fake import FakeChatProvider, FakeEmbedProvider
from app.ai.providers.foundry import FoundryAnthropicChat, FoundryOpenAIChat, FoundryOpenAIEmbed
from app.core.config import Settings

__all__ = ["ChatProvider", "EmbedProvider", "chat_provider_for", "embed_provider_for"]


def _check_foundry(settings: Settings) -> None:
    problems = settings.ai_config_problems()
    if problems:
        raise AIError("config", "; ".join(problems))


def chat_provider_for(settings: Settings) -> ChatProvider:
    if settings.ai_provider == "fake":
        return FakeChatProvider()
    _check_foundry(settings)
    key = settings.azure_ai_api_key.get_secret_value()
    cls = FoundryAnthropicChat if settings.ai_chat_api == "anthropic" else FoundryOpenAIChat
    return cls(settings.azure_ai_endpoint, key, settings.ai_chat_deployment)


def embed_provider_for(settings: Settings) -> EmbedProvider:
    if settings.ai_provider == "fake":
        return FakeEmbedProvider()
    _check_foundry(settings)
    if not settings.ai_embed_deployment:
        raise AIError("config", "AI_EMBED_DEPLOYMENT is not set")
    return FoundryOpenAIEmbed(
        settings.azure_ai_endpoint,
        settings.azure_ai_api_key.get_secret_value(),
        settings.ai_embed_deployment,
    )
