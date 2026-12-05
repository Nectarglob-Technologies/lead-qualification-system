"""Structured (JSON) answers checked against a pydantic schema.

The model is told to answer with one JSON object matching the schema. The reply is parsed
(code fences and surrounding text are tolerated) and validated. If it does not fit, the gateway
asks once more, telling the model what was wrong.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ValidationError


def schema_instructions(schema: type[BaseModel]) -> str:
    """Text appended to the system prompt describing the expected JSON."""
    spec = json.dumps(schema.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
    return (
        "Answer with exactly one JSON object and nothing else (no explanation, no code fences). "
        f"It must match this JSON Schema:\n{spec}"
    )


def extract_json(text: str) -> Any:
    """Parse the first JSON object in the text. Raises ValueError if there is none."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else ""
        cleaned = cleaned.rsplit("```", 1)[0]
    cleaned = cleaned.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for index, char in enumerate(cleaned):
        if char == "{":
            try:
                value, _ = decoder.raw_decode(cleaned[index:])
            except json.JSONDecodeError:
                continue
            return value
    raise ValueError("the answer contains no JSON object")


def parse_structured[T: BaseModel](text: str, schema: type[T]) -> T:
    """Parse and validate; raises ValueError with a short, model-readable reason."""
    data = extract_json(text)
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or '(root)'}: {err['msg']}"
            for err in exc.errors()[:10]
        )
        raise ValueError(f"the JSON does not match the schema ({problems})") from exc


def repair_message(reason: str) -> str:
    return (
        f"Your previous answer could not be used: {reason}. "
        "Reply again with only the corrected JSON object."
    )
