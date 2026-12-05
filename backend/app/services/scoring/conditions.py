"""Evaluating rule conditions (Step 20). Their shape is checked when saved (rule_conditions).

    {"metric": "reply_minutes", "op": "lte", "value": 60}        a number the system measured
    {"field": "sentiment", "op": "eq", "value": "negative"}      a value about the lead
    {"metric": "days_since_last_inbound", "op": "gte", "value": 7, "lt": 14}   + upper bound
    {"any": [...]} / {"all": [...]}

A test whose metric or field is unknown (None) is false, whatever the operator, so a rule
never fires on missing information ("no reply yet" is not "replied slowly").
"""

from __future__ import annotations

from typing import Any


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _same(a: Any, b: Any) -> bool:
    x, y = _number(a), _number(b)
    if x is not None and y is not None:
        return x == y
    return str(a).strip().lower() == str(b).strip().lower() if a is not None else False


def test(condition: dict[str, Any], facts: dict[str, Any]) -> bool:
    if "any" in condition:
        return any(test(item, facts) for item in condition["any"])
    if "all" in condition:
        return all(test(item, facts) for item in condition["all"])
    name = condition.get("metric") or condition.get("field")
    actual = facts.get(name)
    if actual is None:
        return False
    op = condition.get("op")
    wanted = condition.get("value")
    if op == "eq":
        result = _same(actual, wanted)
    elif op == "ne":
        result = not _same(actual, wanted)
    elif op == "in":
        result = any(_same(actual, w) for w in (wanted or []))
    elif op == "not_in":
        result = not any(_same(actual, w) for w in (wanted or []))
    else:
        x, y = _number(actual), _number(wanted)
        if x is None or y is None:
            return False
        result = {"gt": x > y, "gte": x >= y, "lt": x < y, "lte": x <= y}.get(op, False)
    if result and "lt" in condition:
        x, upper = _number(actual), _number(condition["lt"])
        result = x is not None and upper is not None and x < upper
    return bool(result)


def names(condition: dict[str, Any]) -> set[str]:
    """Every metric / field a condition reads (for showing which facts mattered)."""
    if "any" in condition or "all" in condition:
        found: set[str] = set()
        for item in condition.get("any") or condition.get("all") or []:
            found |= names(item)
        return found
    name = condition.get("metric") or condition.get("field")
    return {name} if name else set()
