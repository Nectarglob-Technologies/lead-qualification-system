"""Checks the shape of rule conditions (engagement and override rules, Step 9).

Conditions are stored as JSON and evaluated later by the scoring engine (Step 20). Here we only
make sure they are well formed, so a typo is caught when the rule is saved, not months later.

A condition is either one test or a group:

    {"metric": "reply_minutes", "op": "lte", "value": 60}           a number measured by the system
    {"field": "sentiment", "op": "eq", "value": "negative"}         a value from the lead's analysis
    {"metric": "days_since_last_inbound", "op": "gte", "value": 7, "lt": 14}   optional upper bound
    {"any": [ ... ]}   at least one inner condition is true
    {"all": [ ... ]}   every inner condition is true
"""

from __future__ import annotations

import re
from typing import Any

OPERATORS = {"eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in"}
NUMERIC_OPERATORS = {"gt", "gte", "lt", "lte"}
MAX_DEPTH = 4
MAX_ITEMS = 20
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,59}$")


def condition_problems(condition: Any, path: str = "condition", depth: int = 0) -> list[str]:
    """Empty list = well formed. Messages say where the problem is (e.g. condition.any[1])."""
    if not isinstance(condition, dict) or not condition:
        return [f"{path} must be a non-empty JSON object"]
    if depth > MAX_DEPTH:
        return [f"{path} is nested too deeply (at most {MAX_DEPTH} levels)"]

    groups = [key for key in ("any", "all") if key in condition]
    if groups:
        if len(condition) != 1:
            return [f"{path} with '{groups[0]}' must not have other keys"]
        items = condition[groups[0]]
        if not isinstance(items, list) or not items:
            return [f"{path}.{groups[0]} must be a non-empty list"]
        if len(items) > MAX_ITEMS:
            return [f"{path}.{groups[0]} has more than {MAX_ITEMS} conditions"]
        problems: list[str] = []
        for i, item in enumerate(items):
            problems += condition_problems(item, f"{path}.{groups[0]}[{i}]", depth + 1)
        return problems

    subject = [key for key in ("metric", "field") if key in condition]
    if len(subject) != 1:
        return [f"{path} needs exactly one of 'metric' or 'field' (or a group 'any'/'all')"]
    problems = []
    name = condition[subject[0]]
    if not isinstance(name, str) or not _NAME.match(name):
        problems.append(f"{path}.{subject[0]} must be a lowercase name like reply_minutes")
    op = condition.get("op")
    if op not in OPERATORS:
        problems.append(f"{path}.op must be one of: {', '.join(sorted(OPERATORS))}")
    if "value" not in condition:
        problems.append(f"{path} needs a 'value'")
    else:
        value = condition["value"]
        if op in NUMERIC_OPERATORS and not _is_number(value):
            problems.append(f"{path}.value must be a number for '{op}'")
        if op in ("in", "not_in") and (not isinstance(value, list) or not value):
            problems.append(f"{path}.value must be a non-empty list for '{op}'")
    if "lt" in condition and not _is_number(condition["lt"]):
        problems.append(f"{path}.lt (upper bound) must be a number")
    extra = set(condition) - {"metric", "field", "op", "value", "lt"}
    if extra:
        problems.append(f"{path} has unknown keys: {', '.join(sorted(extra))}")
    return problems


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)
