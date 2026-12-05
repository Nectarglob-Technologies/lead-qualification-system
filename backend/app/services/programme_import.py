"""Programme CSV import (Step 7): parse -> validate -> report -> save (all or nothing).

One row per programme, matched by `code`: a new code is created, an existing one is updated.
Only the columns present in the file are applied, so a file with just `code,total_fee_inr`
updates fees and leaves everything else alone. An empty cell clears that field.

Columns (see docs/programmes_template.csv):
  code                                         required column; name is needed for new codes
  university, level, mode, duration_months, total_fee_inr, emi_from_inr,
  description, brochure_url, is_active
  specialisations, aliases, accreditations     several values separated by |
  min_qualification, min_graduation_pct,       eligibility rule; if all are empty in a row,
  min_work_experience_years, min_age,          the programme's rule is left as it is
  eligibility_notes

Default is a dry run: the report shows what WOULD happen and nothing is saved. With
dry_run=False the import saves only when no row has an error.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Programme, StaffUser
from app.models.enums import ProgrammeLevel, ProgrammeMode, Qualification
from app.services import catalogue_service as cat

MAX_BYTES = 1_000_000
MAX_ROWS = 2000
LIST_SEPARATOR = "|"

PROGRAMME_COLUMNS = (
    "name",
    "university",
    "level",
    "mode",
    "specialisations",
    "duration_months",
    "total_fee_inr",
    "emi_from_inr",
    "aliases",
    "description",
    "accreditations",
    "brochure_url",
)
ELIGIBILITY_COLUMNS = {  # CSV column -> rule field
    "min_qualification": "min_qualification",
    "min_graduation_pct": "min_graduation_pct",
    "min_work_experience_years": "min_work_experience_years",
    "min_age": "min_age",
    "eligibility_notes": "notes",
}
KNOWN_COLUMNS = {"code", "is_active", *PROGRAMME_COLUMNS, *ELIGIBILITY_COLUMNS}

_TRUE = {"true", "yes", "y", "1", "active"}
_FALSE = {"false", "no", "n", "0", "inactive"}
_MONEY_JUNK = re.compile(r"(?i)(₹|rs\.?|inr|,|\s)")


class ImportFileError(ValueError):
    """The file as a whole cannot be read (wrong encoding, missing columns, too big)."""


@dataclass
class RowReport:
    line: int  # line number in the file (header = line 1)
    code: str | None
    outcome: str = "unchanged"  # created | updated | unchanged | error
    changes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class ImportReport:
    dry_run: bool
    saved: bool = False
    total_rows: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    errors: int = 0
    warnings: list[str] = field(default_factory=list)
    rows: list[RowReport] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class _Plan:
    report: RowReport
    values: dict[str, Any] = field(default_factory=dict)  # programme fields given in the file
    is_active: bool | None = None
    eligibility: dict[str, Any] | None = None  # rule fields given (None = leave rule alone)
    existing: Programme | None = None


# ---------------------------------------------------------------------------
# Cell parsers: return the value or raise ValueError with a short reason
# ---------------------------------------------------------------------------
def _text(raw: str) -> str | None:
    return cat.tidy_text(raw)


def _list(raw: str, label: str) -> list[str]:
    if not (raw or "").strip():
        return []
    parts = raw.split(LIST_SEPARATOR)
    if label == "aliases":
        return cat.normalise_aliases(parts)
    return cat.tidy_list(parts, label)


def _int(raw: str, label: str, low: int, high: int) -> int | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        value = int(text)
    except ValueError:
        raise ValueError(f"{label} must be a whole number, got '{text}'") from None
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}, got {value}")
    return value


def _decimal(raw: str, label: str, high: Decimal | None = None) -> Decimal | None:
    text = _MONEY_JUNK.sub("", raw or "")
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{label} must be a number, got '{raw.strip()}'") from None
    if not value.is_finite() or value < 0:
        raise ValueError(f"{label} must be 0 or more")
    if high is not None and value > high:
        raise ValueError(f"{label} must be at most {high}")
    return value


def _choice(raw: str, label: str, allowed: set[str]) -> str | None:
    text = (raw or "").strip().lower()
    if not text:
        return None
    if text not in allowed:
        raise ValueError(f"{label} '{raw.strip()}' is not one of: {', '.join(sorted(allowed))}")
    return text


def _bool(raw: str, label: str) -> bool | None:
    text = (raw or "").strip().lower()
    if not text:
        return None
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"{label} must be true or false, got '{raw.strip()}'")


def _url(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    if not text.lower().startswith(("http://", "https://")) or " " in text:
        raise ValueError(f"brochure_url must be a web address starting with https://, got '{text}'")
    return text


def _programme_value(column: str, raw: str) -> Any:
    if column in ("specialisations", "aliases", "accreditations"):
        return _list(raw, column)
    if column == "level":
        return _choice(raw, "level", {v.value for v in ProgrammeLevel})
    if column == "mode":
        return _choice(raw, "mode", {v.value for v in ProgrammeMode})
    if column == "duration_months":
        return _int(raw, "duration_months", 1, 120)
    if column in ("total_fee_inr", "emi_from_inr"):
        return _decimal(raw, column, Decimal("9999999999.99"))
    if column == "brochure_url":
        return _url(raw)
    return _text(raw)  # name, university, description


def _eligibility_value(column: str, raw: str) -> Any:
    if column == "min_qualification":
        return _choice(raw, "min_qualification", {v.value for v in Qualification})
    if column == "min_graduation_pct":
        return _decimal(raw, column, Decimal(100))
    if column == "min_work_experience_years":
        return _decimal(raw, column, Decimal(50))
    if column == "min_age":
        return _int(raw, "min_age", 10, 100)
    return _text(raw)  # eligibility_notes


# ---------------------------------------------------------------------------
# Reading the file
# ---------------------------------------------------------------------------
def read_csv(content: bytes) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """(columns, [(line, row)]). Blank lines are skipped. Raises ImportFileError."""
    if len(content) > MAX_BYTES:
        raise ImportFileError(f"The file is larger than {MAX_BYTES // 1_000_000} MB.")
    try:
        text = content.decode("utf-8-sig")  # Excel's "CSV UTF-8" starts with a BOM
    except UnicodeDecodeError:
        raise ImportFileError(
            "The file is not UTF-8. In Excel use File > Save As > 'CSV UTF-8 (Comma delimited)'."
        ) from None
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader)
    except StopIteration:
        raise ImportFileError("The file is empty.") from None
    columns = [h.strip().lower() for h in header]
    if len(set(columns)) != len(columns):
        duplicates = sorted({c for c in columns if columns.count(c) > 1})
        raise ImportFileError(f"Columns appear twice: {', '.join(duplicates)}.")
    if "code" not in columns:
        raise ImportFileError("Required columns are missing: code.")

    rows: list[tuple[int, dict[str, str]]] = []
    for cells in reader:
        line = reader.line_num
        if not any(cell.strip() for cell in cells):
            continue
        if len(rows) >= MAX_ROWS:
            raise ImportFileError(f"The file has more than {MAX_ROWS} programme rows.")
        padded = cells + [""] * (len(columns) - len(cells))
        row = dict(zip(columns, padded, strict=False))
        if len(cells) > len(columns) and any(c.strip() for c in cells[len(columns) :]):
            row["__extra__"] = "yes"
        rows.append((line, row))
    return columns, rows


# ---------------------------------------------------------------------------
# Planning: what each row would change
# ---------------------------------------------------------------------------
def _plan_row(session: Session, columns: list[str], line: int, row: dict[str, str]) -> _Plan:
    report = RowReport(line=line, code=None)
    plan = _Plan(report=report)
    if row.get("__extra__"):
        report.errors.append("the row has more cells than there are columns")
    try:
        report.code = cat.normalise_code(row.get("code", ""))
    except ValueError as error:
        report.code = (row.get("code") or "").strip() or None
        report.errors.append(str(error))
        return plan

    for column in PROGRAMME_COLUMNS:
        if column in columns:
            try:
                plan.values[column] = _programme_value(column, row.get(column, ""))
            except ValueError as error:
                report.errors.append(str(error))
    if "is_active" in columns:
        try:
            plan.is_active = _bool(row.get("is_active", ""), "is_active")
        except ValueError as error:
            report.errors.append(str(error))

    present = [c for c in ELIGIBILITY_COLUMNS if c in columns]
    if any((row.get(c) or "").strip() for c in present):
        plan.eligibility = {}
        for column in present:
            try:
                plan.eligibility[ELIGIBILITY_COLUMNS[column]] = _eligibility_value(
                    column, row.get(column, "")
                )
            except ValueError as error:
                report.errors.append(str(error))

    plan.existing = session.get(Programme, report.code)
    if plan.existing is None and not plan.values.get("name"):
        report.errors.append("name is required for a new programme")
    if plan.existing is not None and "name" in plan.values and not plan.values["name"]:
        report.errors.append("name cannot be empty")

    current = plan.existing
    total = plan.values.get("total_fee_inr", current.total_fee_inr if current else None)
    emi = plan.values.get("emi_from_inr", current.emi_from_inr if current else None)
    try:
        cat.check_fees(total, emi)
    except ValueError as error:
        report.errors.append(str(error))
    return plan


def _describe_changes(plan: _Plan) -> None:
    report, current = plan.report, plan.existing
    if report.errors:
        report.outcome = "error"
        return
    if current is None:
        report.outcome = "created"
        report.changes = sorted(k for k, v in plan.values.items() if v not in (None, []))
        if plan.eligibility:
            report.changes.append("eligibility")
        return
    changes = [k for k, v in plan.values.items() if cat._plain(getattr(current, k)) != v]
    if plan.is_active is not None and plan.is_active != current.is_active:
        changes.append("is_active")
    if plan.eligibility is not None:
        rule = current.eligibility_rule
        if rule is None or any(
            cat._plain(getattr(rule, k)) != v for k, v in plan.eligibility.items()
        ):
            changes.append("eligibility")
    report.changes = sorted(changes)
    report.outcome = "updated" if changes else "unchanged"


def _check_aliases_across_file(session: Session, plans: list[_Plan]) -> None:
    """Every alias may belong to one active programme AFTER the import."""
    in_file = {p.report.code for p in plans if p.report.code}
    final: dict[str, tuple[bool, list[str]]] = {}  # code -> (active, aliases) for file rows
    for plan in plans:
        code = plan.report.code
        if not code or plan.report.errors:
            continue
        current = plan.existing
        active = (
            plan.is_active
            if plan.is_active is not None
            else (current.is_active if current else True)
        )
        aliases = plan.values.get("aliases", list(current.aliases) if current else [])
        final[code] = (active, aliases)

    owners: dict[str, list[str]] = {}
    for code, (active, aliases) in final.items():
        if active:
            for alias in aliases:
                owners.setdefault(alias, []).append(code)
    if owners:
        stmt = select(Programme.code, Programme.aliases).where(
            Programme.is_active.is_(True),
            Programme.aliases.overlap(list(owners)),
            Programme.code.not_in(list(in_file)),
        )
        for code, aliases in session.execute(stmt):
            for alias in aliases:
                if alias in owners:
                    owners[alias].append(code)

    by_code = {p.report.code: p for p in plans if p.report.code}
    for alias, codes in sorted(owners.items()):
        if len(codes) < 2:
            continue
        for code in codes:
            plan = by_code.get(code)
            if plan is not None and code in final:
                others = ", ".join(c for c in codes if c != code)
                plan.report.errors.append(f"alias '{alias}' is also used by {others}")


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def import_programmes(
    session: Session, content: bytes, *, dry_run: bool = True, actor: StaffUser | None = None
) -> ImportReport:
    """Build the report; save only if dry_run is False and there are no errors. Flushes.

    Raises ImportFileError when the file itself cannot be read.
    """
    columns, rows = read_csv(content)
    report = ImportReport(dry_run=dry_run, total_rows=len(rows))
    unknown = sorted(set(columns) - KNOWN_COLUMNS - {""})
    if unknown:
        report.warnings.append(f"These columns are not used and were ignored: {', '.join(unknown)}")

    plans: list[_Plan] = []
    seen: dict[str, int] = {}
    for line, row in rows:
        plan = _plan_row(session, columns, line, row)
        code = plan.report.code
        if code and code in seen:
            plan.report.errors.append(f"code {code} already appears on line {seen[code]}")
        elif code:
            seen[code] = line
        plans.append(plan)

    _check_aliases_across_file(session, plans)
    for plan in plans:
        _describe_changes(plan)
        report.rows.append(plan.report)
    for outcome in ("created", "updated", "unchanged"):
        setattr(report, outcome, sum(r.outcome == outcome for r in report.rows))
    report.errors = sum(r.outcome == "error" for r in report.rows)

    if dry_run or report.errors or not rows:
        return report
    for plan in plans:
        if plan.report.outcome in ("created", "updated"):
            _save(session, plan, actor)
    session.flush()
    report.saved = True
    return report


def _save(session: Session, plan: _Plan, actor: StaffUser | None) -> None:
    code = plan.report.code
    programme = plan.existing
    if programme is None:
        programme = cat.create_programme(
            session,
            code,
            plan.values,
            actor,
            is_active=True if plan.is_active is None else plan.is_active,
            check_aliases=False,  # checked for the whole file above
        )
    else:
        cat.update_programme(session, programme, plan.values, actor, check_aliases=False)
        if plan.is_active is not None and plan.is_active != programme.is_active:
            cat.set_programme_active(session, programme, plan.is_active, actor, check_aliases=False)
    if plan.eligibility is not None:
        rule = programme.eligibility_rule
        data = {f: getattr(rule, f) for f in cat.ELIGIBILITY_FIELDS} if rule else {}
        data.update(plan.eligibility)
        cat.put_eligibility(session, programme, data, actor)
