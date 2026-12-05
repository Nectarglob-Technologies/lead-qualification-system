"""AI model gateway (Step 5): every AI call in the project goes through here.

    from app.ai import Message, build_gateway
    gateway = build_gateway(settings)

Providers: "fake" (offline, default) or "foundry" (Azure AI Foundry: Claude via the Anthropic
API, GPT and embeddings via the OpenAI v1 API). See gateway.py for the full usage.
"""

from app.ai.errors import AIError
from app.ai.gateway import AIGateway, build_gateway
from app.ai.prompts import PromptTemplate, load_prompt
from app.ai.types import (
    EMBEDDING_DIMENSIONS,
    EmbedResult,
    Message,
    StructuredResult,
    TextResult,
    Usage,
)

__all__ = [
    "EMBEDDING_DIMENSIONS",
    "AIError",
    "AIGateway",
    "EmbedResult",
    "Message",
    "PromptTemplate",
    "StructuredResult",
    "TextResult",
    "Usage",
    "build_gateway",
    "load_prompt",
]
