"""JSON parsing, schema instructions, and the offline fake provider."""

from __future__ import annotations

import json
import math
from typing import Literal

import pytest
from pydantic import BaseModel, Field

from app.ai.providers.fake import (
    FakeChatProvider,
    FakeEmbedProvider,
    fake_vector,
    sample_from_schema,
)
from app.ai.structured import extract_json, parse_structured, schema_instructions
from app.ai.types import EMBEDDING_DIMENSIONS, ChatCall, Message


class Budget(BaseModel):
    amount_inr: int | None = None
    currency: Literal["INR", "USD"]


class Extraction(BaseModel):
    intent: Literal["interested", "not_interested", "unclear"]
    budget: Budget
    programmes: list[str]
    confidence: float = Field(ge=0, le=1)
    note: str = Field(min_length=2, max_length=3)


def test_extract_json_tolerates_fences_and_text():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! Here it is: {"a": {"b": 2}} Hope that helps.') == {"a": {"b": 2}}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_parse_structured_explains_schema_problems():
    with pytest.raises(ValueError) as info:
        parse_structured('{"intent": "maybe"}', Extraction)
    assert "intent" in str(info.value)


def test_schema_instructions_are_one_line_json_schema():
    text = schema_instructions(Extraction)
    schema_line = text.split("JSON Schema:\n", 1)[1]
    assert "\n" not in schema_line
    assert json.loads(schema_line)["title"] == "Extraction"


def test_sample_from_schema_satisfies_the_model():
    sample = sample_from_schema(Extraction.model_json_schema())
    model = Extraction.model_validate(sample)
    assert model.intent == "interested"
    assert model.budget.currency == "INR"


def test_fake_chat_answers_structured_requests_with_valid_json():
    call = ChatCall(
        [Message("user", "hello")], system=schema_instructions(Extraction), json_output=True
    )
    reply = FakeChatProvider().chat(call, timeout=1)
    assert Extraction.model_validate_json(reply.text)
    assert reply.tokens_in > 0 and reply.tokens_out > 0


def test_fake_chat_plain_and_connection_check():
    provider = FakeChatProvider()
    plain = provider.chat(ChatCall([Message("user", "Summarise this")]), timeout=1)
    assert plain.text.startswith("[fake reply]")
    check = provider.chat(
        ChatCall([Message("user", "Reply with the single word OK and nothing else.")]), timeout=1
    )
    assert check.text == "OK"


def test_fake_vectors_are_repeatable_unit_vectors():
    a = fake_vector("hello", EMBEDDING_DIMENSIONS)
    assert len(a) == 1536
    assert math.isclose(sum(v * v for v in a), 1.0, rel_tol=1e-9)
    assert a == fake_vector("hello", EMBEDDING_DIMENSIONS)
    assert a != fake_vector("hello!", EMBEDDING_DIMENSIONS)
    result = FakeEmbedProvider().embed(["a", "b"], 1536, timeout=1)
    assert len(result.vectors) == 2 and result.tokens_in >= 2
