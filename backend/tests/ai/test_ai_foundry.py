"""Foundry providers, tested with stand-ins for the openai / anthropic client objects.

These check exactly what is sent to Azure (deployment name, parameters, addresses) and how
answers are read back, without any network access or the real libraries.
"""

from __future__ import annotations

import builtins
from types import SimpleNamespace

import pytest
from tests.ai.helpers import FakeStatusError

from app.ai.errors import AIError
from app.ai.providers.foundry import (
    FoundryAnthropicChat,
    FoundryOpenAIChat,
    FoundryOpenAIEmbed,
    anthropic_base_url,
    openai_base_url,
)
from app.ai.types import ChatCall, Message

ENDPOINT = "https://lq-test.services.ai.azure.com"


class Recorder:
    """Stands in for client.messages / client.chat.completions / client.embeddings."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


def test_foundry_addresses():
    assert openai_base_url(ENDPOINT) == f"{ENDPOINT}/openai/v1/"
    assert anthropic_base_url(ENDPOINT + "/") == f"{ENDPOINT}/anthropic/"


# --- Claude ------------------------------------------------------------------------------
def claude_response(text="Hello", stop="end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text), SimpleNamespace(type="thinking")],
        usage=SimpleNamespace(input_tokens=12, output_tokens=3),
        stop_reason=stop,
    )


def test_claude_request_and_answer():
    messages = Recorder(claude_response("Hi"))
    provider = FoundryAnthropicChat(
        ENDPOINT, "key", "claude-lq", client=SimpleNamespace(messages=messages)
    )
    call = ChatCall(
        [Message("user", "a"), Message("assistant", "b"), Message("user", "c")],
        system="Be brief",
        max_tokens=64,
        temperature=0.2,
    )
    reply = provider.chat(call, timeout=30)
    sent = messages.calls[0]
    assert sent["model"] == "claude-lq"  # the deployment name
    assert sent["max_tokens"] == 64
    assert sent["system"] == "Be brief"
    assert sent["temperature"] == 0.2
    assert sent["timeout"] == 30
    assert [m["role"] for m in sent["messages"]] == ["user", "assistant", "user"]
    assert (reply.text, reply.tokens_in, reply.tokens_out, reply.stop_reason) == (
        "Hi",
        12,
        3,
        "end_turn",
    )


def test_claude_leaves_out_optional_parameters():
    messages = Recorder(claude_response())
    provider = FoundryAnthropicChat(ENDPOINT, "k", "c", client=SimpleNamespace(messages=messages))
    provider.chat(ChatCall([Message("user", "x")]), timeout=5)
    assert "system" not in messages.calls[0]
    assert "temperature" not in messages.calls[0]


def test_claude_errors_become_ai_errors():
    messages = Recorder(FakeStatusError(401, "invalid api key"))
    provider = FoundryAnthropicChat(ENDPOINT, "k", "c", client=SimpleNamespace(messages=messages))
    with pytest.raises(AIError) as info:
        provider.chat(ChatCall([Message("user", "x")]), timeout=5)
    assert info.value.kind == "auth"


# --- GPT / OpenAI v1 ---------------------------------------------------------------------
def gpt_response(text="Hello"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason="stop")],
        usage=SimpleNamespace(prompt_tokens=20, completion_tokens=4),
    )


def gpt_client(completions):
    return SimpleNamespace(chat=SimpleNamespace(completions=completions))


def test_gpt_request_and_answer():
    completions = Recorder(gpt_response("Hi"))
    provider = FoundryOpenAIChat(ENDPOINT, "k", "gpt-lq", client=gpt_client(completions))
    reply = provider.chat(
        ChatCall([Message("user", "x")], system="Sys", max_tokens=99, json_output=True), timeout=9
    )
    sent = completions.calls[0]
    assert sent["model"] == "gpt-lq"
    assert sent["messages"][0] == {"role": "system", "content": "Sys"}
    assert sent["max_completion_tokens"] == 99
    assert "response_format" not in sent  # JSON is asked for in the instructions
    assert "temperature" not in sent
    assert (reply.text, reply.tokens_in, reply.tokens_out) == ("Hi", 20, 4)


def test_gpt_switches_to_max_tokens_when_the_model_needs_it():
    rejected = FakeStatusError(400, "Unsupported parameter: 'max_completion_tokens'")
    completions = Recorder(rejected, gpt_response(), gpt_response())
    provider = FoundryOpenAIChat(ENDPOINT, "k", "mistral-lq", client=gpt_client(completions))
    provider.chat(ChatCall([Message("user", "x")], max_tokens=10), timeout=5)
    provider.chat(ChatCall([Message("user", "y")], max_tokens=10), timeout=5)
    assert "max_completion_tokens" in completions.calls[0]
    assert completions.calls[1]["max_tokens"] == 10
    assert completions.calls[2]["max_tokens"] == 10  # remembered


def test_gpt_other_bad_requests_are_not_retried_with_max_tokens():
    completions = Recorder(FakeStatusError(400, "content filter"), gpt_response())
    provider = FoundryOpenAIChat(ENDPOINT, "k", "gpt", client=gpt_client(completions))
    with pytest.raises(AIError) as info:
        provider.chat(ChatCall([Message("user", "x")]), timeout=5)
    assert info.value.kind == "bad_request"
    assert len(completions.calls) == 1


# --- embeddings --------------------------------------------------------------------------
def embedding_response(*vectors):
    data = [SimpleNamespace(index=i, embedding=v) for i, v in enumerate(vectors)]
    return SimpleNamespace(data=list(reversed(data)), usage=SimpleNamespace(prompt_tokens=8))


def test_embeddings_request_and_order():
    embeddings = Recorder(embedding_response([1.0] * 4, [2.0] * 4))
    provider = FoundryOpenAIEmbed(
        ENDPOINT, "k", "embed-lq", client=SimpleNamespace(embeddings=embeddings)
    )
    result = provider.embed(["a", "b"], dimensions=4, timeout=5)
    sent = embeddings.calls[0]
    assert (sent["model"], sent["input"], sent["dimensions"]) == ("embed-lq", ["a", "b"], 4)
    assert result.vectors == [[1.0] * 4, [2.0] * 4]  # put back in input order
    assert result.tokens_in == 8


def test_wrong_embedding_length_is_reported():
    embeddings = Recorder(embedding_response([1.0] * 3))
    provider = FoundryOpenAIEmbed(ENDPOINT, "k", "e", client=SimpleNamespace(embeddings=embeddings))
    with pytest.raises(AIError) as info:
        provider.embed(["a"], dimensions=4, timeout=5)
    assert info.value.kind == "invalid_output"
    assert "text-embedding-3" in info.value.detail


# --- missing libraries -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("provider", "package"),
    [
        (FoundryAnthropicChat(ENDPOINT, "k", "c"), "anthropic"),
        (FoundryOpenAIChat(ENDPOINT, "k", "g"), "openai"),
    ],
)
def test_missing_library_is_a_clear_config_error(monkeypatch, provider, package):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == package:
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(AIError) as info:
        provider.chat(ChatCall([Message("user", "x")]), timeout=5)
    assert info.value.kind == "config"
    assert package in info.value.detail and "setup.ps1" in info.value.detail
