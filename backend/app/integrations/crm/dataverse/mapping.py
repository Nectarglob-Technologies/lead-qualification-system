"""Dataverse rows <-> our field names, driven by schema.py.

Reading turns every value into the text a CSV export would hold, so the Phase 3 row rules
(app.services.lead_parsing.map_row) treat it exactly like a file:
    text      -> as stored
    date      -> 2026-09-20 (Dataverse date-only value, no time zone shift)
    date+time -> the India date of that moment (UTC 2026-09-24T18:30Z -> 2026-09-25)
    yes/no    -> "yes" / "no" (empty when not set)
    opt_out   -> "yes" when Do not contact OR DND is Yes
Writing (sandbox seed only) turns sample text into typed Dataverse values with the same
Phase 3 parsers (parse_date, parse_yes_no).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

from app.integrations.crm.dataverse import schema as S
from app.services.lead_parsing import parse_date, parse_yes_no

IST = timezone(timedelta(hours=5, minutes=30))
FORMATTED = "@OData.Community.Display.V1.FormattedValue"


def parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _text(row: dict, prefix: str, column: S.Column) -> str:
    name = S.logical(prefix, column.name)
    value = row.get(name)
    if value is None or value == "":
        return ""
    if column.kind == "bool":
        return "yes" if value is True else "no" if value is False else ""
    if column.kind == "date":
        return str(value)[:10]
    if column.kind == "datetime":
        moment = parse_timestamp(str(value))
        return moment.astimezone(IST).date().isoformat() if moment else ""
    if column.kind == "choice":
        return str(row.get(name + FORMATTED) or value)
    return str(value).strip()


def select_columns(prefix: str, table: S.Table) -> list[str]:
    """$select for a table: its id, every column in schema.py, lookups and modifiedon."""
    names = [S.primary_key(prefix, table), "modifiedon"]
    names += [S.logical(prefix, c.name) for c in table.all_columns()]
    names += [S.lookup_value_column(prefix, lookup) for lookup in table.lookups]
    return names


def row_fields(row: dict, prefix: str, table: S.Table) -> dict[str, str]:
    """{our field: text} for the columns of `table` that fill one of our fields."""
    fields: dict[str, str] = {}
    for column in table.all_columns():
        if not column.field or column.field == "opt_out":
            continue
        text = _text(row, prefix, column)
        if text:
            fields[column.field] = text
    opt_out = [_text(row, prefix, c) for c in table.columns if c.field == "opt_out"]
    if "yes" in opt_out:
        fields["opt_out"] = "yes"
    elif "no" in opt_out:
        fields["opt_out"] = "no"
    for lookup in table.lookups:  # the assigned counsellor's name, if no name was typed
        if lookup.name == "assignedcounsellor" and "counsellor_name" not in fields:
            name = row.get(S.lookup_value_column(prefix, lookup) + FORMATTED)
            if name:
                fields["counsellor_name"] = str(name)
    return fields


def is_test(row: dict, prefix: str) -> bool:
    return row.get(S.logical(prefix, S.TEST_FLAG)) is True


# ---------------------------------------------------------------------------------------
# Sample text -> Dataverse values (used only by the sandbox seed script)
# ---------------------------------------------------------------------------------------
def _ten_am_ist_utc(day: date) -> str:
    moment = datetime.combine(day, time(10, 0), IST)  # 10:00 India time on that day
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_dataverse(
    fields: dict[str, str], prefix: str, table: S.Table
) -> tuple[dict[str, Any], list[str]]:
    """Typed values for a new row from sample text; warnings for values that do not fit."""
    payload: dict[str, Any] = {}
    warnings: list[str] = []
    for column in table.all_columns():
        if not column.field or column.owner in ("agent", "system"):
            continue
        raw = (fields.get(column.field) or "").strip()
        if not raw:
            continue
        name = S.logical(prefix, column.name)
        if column.field == "opt_out" and column.name != "dnd":
            continue  # the sample files have one DND / opt-out column: it goes to yp_dnd
        try:
            if column.kind == "bool":
                value = parse_yes_no(raw)
                if value is not None:
                    payload[name] = value
            elif column.kind == "date":
                day = parse_date(raw)
                if day:
                    payload[name] = day.isoformat()
            elif column.kind == "datetime":
                day = parse_date(raw)
                if day:
                    payload[name] = _ten_am_ist_utc(day)
            else:
                limit = column.max_length or 4000
                if len(raw) > limit:
                    warnings.append(f"{column.field}: cut to {limit} characters")
                payload[name] = raw[:limit]
        except ValueError as error:
            warnings.append(f"{column.field}: {error} (left empty)")
    return payload, warnings
