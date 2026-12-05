"""Test doubles for the AI tests: scripted providers and an in-memory Memurai."""

from __future__ import annotations

from app.ai.types import ChatCall, ProviderEmbeddings, ProviderReply
from app.core.config import Settings


def ai_settings(**overrides) -> Settings:
    values = {"app_env": "test", "jwt_secret_key": "ai-unit-test-secret-key-0123456789-abcdef"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


FOUNDRY = {
    "ai_provider": "foundry",
    "azure_ai_endpoint": "https://lq-test.services.ai.azure.com",
    "azure_ai_api_key": "test-key-value",
    "ai_chat_deployment": "claude-lq",
    "ai_embed_deployment": "embed-lq",
}


class ScriptedChat:
    """Returns (or raises) the given items in order; records every call."""

    def __init__(self, *items, api: str = "anthropic", model: str = "claude-lq") -> None:
        self.items = list(items)
        self.calls: list[ChatCall] = []
        self.api = api
        self.model = model

    def chat(self, call: ChatCall, timeout: float) -> ProviderReply:
        self.calls.append(call)
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, ProviderReply):
            return item
        return ProviderReply(str(item), 100, 20, self.model, "end_turn")


class ScriptedEmbed:
    def __init__(self, *errors, api: str = "openai", model: str = "embed-lq") -> None:
        self.errors = list(errors)
        self.batches: list[list[str]] = []
        self.api = api
        self.model = model

    def embed(self, texts, dimensions, timeout) -> ProviderEmbeddings:
        if self.errors:
            raise self.errors.pop(0)
        self.batches.append(list(texts))
        return ProviderEmbeddings([[0.0] * dimensions for _ in texts], 5 * len(texts), self.model)


class MemoryRedis:
    """Just enough of the redis client for DailyBudget."""

    def __init__(self, fail: bool = False) -> None:
        self.data: dict[str, float] = {}
        self.ttl: dict[str, int] = {}
        self.fail = fail

    def get(self, key):
        if self.fail:
            raise ConnectionError("Memurai down")
        value = self.data.get(key)
        return None if value is None else str(value)

    def pipeline(self):
        if self.fail:
            raise ConnectionError("Memurai down")
        return _Pipe(self)


class _Pipe:
    def __init__(self, redis: MemoryRedis) -> None:
        self.redis = redis
        self.ops: list = []

    def incrbyfloat(self, key, amount):
        self.ops.append(("incr", key, amount))

    def expire(self, key, seconds):
        self.ops.append(("expire", key, seconds))

    def execute(self):
        for op, key, value in self.ops:
            if op == "incr":
                self.redis.data[key] = self.redis.data.get(key, 0.0) + value
            else:
                self.redis.ttl[key] = value
        return []


class FakeStatusError(Exception):
    """Looks like openai/anthropic APIStatusError: has status_code and response.headers."""

    def __init__(self, status: int, message: str = "error", headers: dict | None = None):
        super().__init__(message)
        self.status_code = status
        self.response = type("Resp", (), {"headers": headers or {}})()


class APITimeoutError(Exception):
    pass


class APIConnectionError(Exception):
    pass
