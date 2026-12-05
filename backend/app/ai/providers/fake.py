"""Offline provider: repeatable answers, no network, no cost. The default (AI_PROVIDER=fake).

Chat: plain text answers echo a short part of the last message. When JSON is requested
(structured output), it builds the smallest object that satisfies the schema in the system
prompt, so code built on the gateway can be developed and tested without Azure.
Embeddings: a fixed-length unit vector derived from a hash of the text (same text = same vector).
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
from typing import Any

from app.ai.types import ChatCall, ProviderEmbeddings, ProviderReply

SCHEMA_MARKER = "It must match this JSON Schema:\n"


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


def sample_from_schema(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> Any:
    """Smallest value that satisfies a (pydantic-generated) JSON Schema."""
    defs = defs if defs is not None else schema.get("$defs", {})
    if "$ref" in schema:
        return sample_from_schema(defs[schema["$ref"].rsplit("/", 1)[-1]], defs)
    if "const" in schema:
        return schema["const"]
    if schema.get("enum"):
        return schema["enum"][0]
    if "default" in schema:
        return schema["default"]
    for key in ("anyOf", "oneOf", "allOf"):
        if schema.get(key):
            options = [o for o in schema[key] if o.get("type") != "null"] or schema[key]
            return sample_from_schema(options[0], defs)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object" or "properties" in schema:
        props = schema.get("properties", {})
        return {name: sample_from_schema(props[name], defs) for name in schema.get("required", [])}
    if kind == "array":
        count = schema.get("minItems", 0)
        return [sample_from_schema(schema.get("items", {}), defs) for _ in range(count)]
    if kind == "string":
        min_len, max_len = schema.get("minLength", 0), schema.get("maxLength")
        text = "fake" if min_len <= 4 else "x" * min_len
        return text[:max_len] if max_len is not None else text
    if kind == "integer":
        return int(schema.get("minimum", 0))
    if kind == "number":
        return float(schema.get("minimum", 0))
    if kind == "boolean":
        return False
    return None


class FakeChatProvider:
    api = "fake"
    model = "fake"

    def chat(self, call: ChatCall, timeout: float) -> ProviderReply:
        last = call.messages[-1].content if call.messages else ""
        system = call.system or ""
        if call.json_output and SCHEMA_MARKER in system:
            schema = json.loads(system.split(SCHEMA_MARKER, 1)[1].strip().splitlines()[0])
            text = json.dumps(sample_from_schema(schema))
        elif "Reply with the single word" in last:
            text = last.rsplit("single word", 1)[1].split()[0]
        else:
            text = f"[fake reply] {last[:60]}"
        prompt_text = system + "".join(m.content for m in call.messages)
        return ProviderReply(text, _tokens(prompt_text), _tokens(text), self.model, "end_turn")


class FakeEmbedProvider:
    api = "fake"
    model = "fake"

    def embed(self, texts: list[str], dimensions: int, timeout: float) -> ProviderEmbeddings:
        return ProviderEmbeddings(
            [fake_vector(t, dimensions) for t in texts], sum(_tokens(t) for t in texts), self.model
        )


def fake_vector(text: str, dimensions: int) -> list[float]:
    values: list[float] = []
    counter = 0
    while len(values) < dimensions:
        digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
        values.extend(v / 2**31 - 1.0 for v in struct.unpack(">8I", digest))
        counter += 1
    vector = values[:dimensions]
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]
