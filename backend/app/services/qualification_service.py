"""Qualification setup (Step 8): what the agent collects, the points per answer, how each
question is asked per language and channel, and per-programme differences.

Rules kept here:
* codes (data points, answer options) are lowercase names and never change; nothing is deleted
  (deactivate instead), except a per-programme difference;
* eligibility and profile data points carry no points (eligibility is a gate, not a score);
* an answer option is worth 0..max_points of its data point; options exist only for 'choice';
* questions are unique per data point + language + channel.

`setup_problems()` checks the whole setup (used by the check endpoint and before a scoring
version can be activated, Step 9). Problems block activation: for each BANT dimension the active
data points must add up to 100 points, and every active choice data point needs active answer
options. Warnings do not block: a scored or required data point without an English question
for any channel (the agent may still infer it from the conversation).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models import AnswerOption, DataPoint, Programme, ProgrammeDataPoint, Question, StaffUser
from app.models.enums import Dimension, ValueType
from app.services.changes import apply_changes, audit, changed_fields, snapshot

SCORED_DIMENSIONS = (Dimension.BUDGET, Dimension.AUTHORITY, Dimension.NEED, Dimension.TIMELINE)
UNSCORED_DIMENSIONS = {Dimension.ELIGIBILITY, Dimension.PROFILE}
DIMENSION_TOTAL = Decimal(100)
MAX_POINTS = Decimal(100)

DATA_POINT_FIELDS = (
    "label",
    "dimension",
    "parameter_code",
    "value_type",
    "max_points",
    "is_required",
    "extraction_hint",
    "sort_order",
    "is_active",
)
OPTION_FIELDS = ("label", "points", "is_disqualifier", "sort_order", "is_active")
QUESTION_FIELDS = ("language", "channel", "question_text", "quick_replies", "is_active")
OVERRIDE_FIELDS = ("is_required", "max_points_override", "is_excluded")

_CODE = re.compile(r"^[a-z][a-z0-9_]{1,49}$")
_OPTION_CODE = re.compile(r"^[a-z0-9][a-z0-9_]{0,49}$")  # e.g. 12th, 3_to_6_months
_PARAM = re.compile(r"^[A-Z][0-9]{1,2}$")
_LANGUAGE = re.compile(r"^([a-z]{2,3}|hinglish)$")
MAX_QUICK_REPLIES = 10
MAX_QUICK_REPLY_LENGTH = 40


# ---------------------------------------------------------------------------
# Field rules (used by the request schemas)
# ---------------------------------------------------------------------------
def normalise_code(value: str, label: str = "code") -> str:
    code = str(value).strip().lower()
    if not _CODE.match(code):
        raise ValueError(f"{label} must be 2-50 lowercase letters, digits or _ (e.g. fee_fit)")
    return code


def normalise_option_code(value: str) -> str:
    code = str(value).strip().lower()
    if not _OPTION_CODE.match(code):
        raise ValueError("code must be 1-50 lowercase letters, digits or _ (e.g. emi, 12th)")
    return code


def normalise_parameter_code(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    code = str(value).strip().upper()
    if not _PARAM.match(code):
        raise ValueError("parameter_code must look like B1, A2 or N3")
    return code


def normalise_language(value: str) -> str:
    code = str(value).strip().lower()
    if not _LANGUAGE.match(code):
        raise ValueError("language must be a short code (en, hi, mr ...) or 'hinglish'")
    return code


def normalise_quick_replies(values: Iterable[Any]) -> list[str]:
    result: list[str] = []
    for raw in values:
        text = " ".join(str(raw).split())
        if not text:
            raise ValueError("quick replies cannot be empty")
        if len(text) > MAX_QUICK_REPLY_LENGTH:
            raise ValueError(
                f"quick reply '{text[:20]}...' is longer than {MAX_QUICK_REPLY_LENGTH}"
            )
        if text not in result:
            result.append(text)
    if len(result) > MAX_QUICK_REPLIES:
        raise ValueError(f"at most {MAX_QUICK_REPLIES} quick replies")
    return result


def _bad(message: str) -> BadRequestError:
    return BadRequestError(message[:1].upper() + message[1:] + ".")


# ---------------------------------------------------------------------------
# Data points
# ---------------------------------------------------------------------------
def data_point_query(*, dimension: str | None = None, active: bool | None = None):
    stmt = (
        select(DataPoint)
        .options(selectinload(DataPoint.answer_options), selectinload(DataPoint.questions))
        .order_by(DataPoint.sort_order, DataPoint.id)
    )
    if dimension:
        stmt = stmt.where(DataPoint.dimension == dimension)
    if active is not None:
        stmt = stmt.where(DataPoint.is_active.is_(active))
    return stmt


def get_data_point(session: Session, data_point_id: int) -> DataPoint:
    point = session.get(DataPoint, data_point_id)
    if point is None:
        raise NotFoundError("Data point not found.")
    return point


def _check_points_rules(values: Mapping[str, Any], options: Iterable[AnswerOption]) -> None:
    dimension, max_points = values["dimension"], Decimal(values["max_points"])
    if dimension in UNSCORED_DIMENSIONS and max_points != 0:
        raise _bad(f"{dimension} data points carry no points: max_points must be 0")
    if max_points > MAX_POINTS:
        raise _bad(f"max_points cannot be above {MAX_POINTS}")
    too_high = [o.code for o in options if o.points > max_points]
    if too_high:
        raise _bad(
            f"answer options {', '.join(too_high)} are worth more than {max_points} points: "
            "lower them first"
        )
    if values["value_type"] != ValueType.CHOICE and any(o.is_active for o in options):
        raise _bad("only 'choice' data points can have answer options: deactivate them first")


def create_data_point(
    session: Session, code: str, data: Mapping[str, Any], actor: StaffUser | None
) -> DataPoint:
    if session.scalar(select(DataPoint.id).where(DataPoint.code == code)) is not None:
        raise ConflictError(f"A data point with code '{code}' already exists.")
    values = dict(data)
    _check_points_rules(values, [])
    point = DataPoint(code=code, **values)
    session.add(point)
    session.flush()
    audit(
        session,
        "data_point",
        point.id,
        "create",
        actor,
        after={"code": code, **snapshot(point, values)},
    )
    return point


def update_data_point(
    session: Session, point: DataPoint, changes: Mapping[str, Any], actor: StaffUser | None
) -> DataPoint:
    changed = changed_fields(point, changes)
    if not changed:
        return point
    merged = {**snapshot(point, DATA_POINT_FIELDS), **changed}
    _check_points_rules(merged, point.answer_options)
    before = apply_changes(point, changed)
    session.flush()
    audit(
        session,
        "data_point",
        point.id,
        "update",
        actor,
        before=before,
        after=snapshot(point, changed),
    )
    return point


# ---------------------------------------------------------------------------
# Answer options
# ---------------------------------------------------------------------------
def get_option(session: Session, option_id: int) -> AnswerOption:
    option = session.get(AnswerOption, option_id)
    if option is None:
        raise NotFoundError("Answer option not found.")
    return option


def _check_option(point: DataPoint, points: Decimal) -> None:
    if point.value_type != ValueType.CHOICE:
        raise _bad(f"data point '{point.code}' is not a 'choice' data point")
    if points < 0 or points > point.max_points:
        raise _bad(f"points must be between 0 and {point.max_points} (max for '{point.code}')")


def create_option(
    session: Session, point: DataPoint, code: str, data: Mapping[str, Any], actor
) -> AnswerOption:
    if any(o.code == code for o in point.answer_options):
        raise ConflictError(f"Data point '{point.code}' already has an option '{code}'.")
    values = dict(data)
    _check_option(point, Decimal(values.get("points") or 0))
    option = AnswerOption(code=code, **values)
    point.answer_options.append(option)
    session.flush()
    audit(
        session,
        "answer_option",
        option.id,
        "create",
        actor,
        after={"data_point": point.code, "code": code, **snapshot(option, values)},
    )
    return option


def update_option(
    session: Session, option: AnswerOption, changes: Mapping[str, Any], actor
) -> AnswerOption:
    changed = changed_fields(option, changes)
    if not changed:
        return option
    if "points" in changed:
        _check_option(option.data_point, Decimal(changed["points"]))
    before = apply_changes(option, changed)
    session.flush()
    audit(
        session,
        "answer_option",
        option.id,
        "update",
        actor,
        before=before,
        after=snapshot(option, changed),
    )
    return option


# ---------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------
def get_question(session: Session, question_id: int) -> Question:
    question = session.get(Question, question_id)
    if question is None:
        raise NotFoundError("Question not found.")
    return question


def _check_question_unique(point: DataPoint, language: str, channel: str, own_id: int | None):
    for q in point.questions:
        if q.language == language and q.channel == channel and q.id != own_id:
            raise ConflictError(
                f"Data point '{point.code}' already has a question for {language} / {channel}: "
                "edit that one instead."
            )


def create_question(session: Session, point: DataPoint, data: Mapping[str, Any], actor) -> Question:
    values = dict(data)
    _check_question_unique(point, values["language"], values["channel"], None)
    question = Question(**values)
    point.questions.append(question)
    session.flush()
    audit(
        session,
        "question",
        question.id,
        "create",
        actor,
        after={"data_point": point.code, **snapshot(question, values)},
    )
    return question


def update_question(session: Session, question: Question, changes: Mapping[str, Any], actor):
    changed = changed_fields(question, changes)
    if not changed:
        return question
    if "language" in changed or "channel" in changed:
        _check_question_unique(
            question.data_point,
            changed.get("language", question.language),
            changed.get("channel", question.channel),
            question.id,
        )
    before = apply_changes(question, changed)
    session.flush()
    audit(
        session,
        "question",
        question.id,
        "update",
        actor,
        before=before,
        after=snapshot(question, changed),
    )
    return question


# ---------------------------------------------------------------------------
# Per-programme differences
# ---------------------------------------------------------------------------
def get_programme(session: Session, code: str) -> Programme:
    programme = session.get(Programme, code.strip().upper())
    if programme is None:
        raise NotFoundError(f"Programme '{code}' was not found.")
    return programme


def programme_overrides(session: Session, code: str) -> dict[int, ProgrammeDataPoint]:
    rows = session.scalars(
        select(ProgrammeDataPoint).where(ProgrammeDataPoint.programme_code == code)
    )
    return {row.data_point_id: row for row in rows}


def effective_setup(session: Session, programme_code: str | None) -> list[dict[str, Any]]:
    """Every data point with the values that apply to one programme (or the default)."""
    overrides = programme_overrides(session, programme_code) if programme_code else {}
    result = []
    for point in session.scalars(data_point_query()):
        row = overrides.get(point.id)
        result.append(
            {
                "data_point_id": point.id,
                "code": point.code,
                "label": point.label,
                "dimension": point.dimension,
                "is_active": point.is_active,
                "is_required": point.is_required
                if row is None or row.is_required is None
                else row.is_required,
                "max_points": point.max_points
                if row is None or row.max_points_override is None
                else row.max_points_override,
                "is_excluded": bool(row and row.is_excluded),
                "has_override": row is not None,
            }
        )
    return result


def put_override(
    session: Session, code: str, point: DataPoint, data: Mapping[str, Any], actor
) -> ProgrammeDataPoint:
    programme = get_programme(session, code)
    values = {field: data.get(field) for field in OVERRIDE_FIELDS}
    values["is_excluded"] = bool(values["is_excluded"])
    override = values["max_points_override"]
    if override is not None:
        if point.dimension in UNSCORED_DIMENSIONS and override != 0:
            raise _bad(f"{point.dimension} data points carry no points")
        too_high = [o.code for o in point.answer_options if o.is_active and o.points > override]
        if too_high:
            raise _bad(
                f"max_points_override {override} is below the points of options "
                f"{', '.join(too_high)}"
            )
    row = session.get(ProgrammeDataPoint, (programme.code, point.id))
    if row is None:
        row = ProgrammeDataPoint(programme_code=programme.code, data_point_id=point.id, **values)
        session.add(row)
        session.flush()
        audit(
            session,
            "programme_data_point",
            f"{programme.code}:{point.code}",
            "create",
            actor,
            after=values,
        )
        return row
    changed = changed_fields(row, values)
    if changed:
        before = apply_changes(row, changed)
        session.flush()
        audit(
            session,
            "programme_data_point",
            f"{programme.code}:{point.code}",
            "update",
            actor,
            before=before,
            after=changed,
        )
    return row


def delete_override(session: Session, code: str, point: DataPoint, actor) -> bool:
    programme = get_programme(session, code)
    row = session.get(ProgrammeDataPoint, (programme.code, point.id))
    if row is None:
        return False
    before = snapshot(row, OVERRIDE_FIELDS)
    session.delete(row)
    session.flush()
    audit(
        session,
        "programme_data_point",
        f"{programme.code}:{point.code}",
        "delete",
        actor,
        before=before,
    )
    return True


# ---------------------------------------------------------------------------
# Whole-setup check
# ---------------------------------------------------------------------------
def setup_problems(session: Session, programme_code: str | None = None) -> dict[str, Any]:
    """{'ok', 'dimension_totals', 'problems'} for the default setup or one programme."""
    if programme_code:
        get_programme(session, programme_code)
    points = {p.id: p for p in session.scalars(data_point_query())}
    totals = {str(d): Decimal(0) for d in SCORED_DIMENSIONS}
    problems: list[str] = []
    warnings: list[str] = []
    for row in effective_setup(session, programme_code):
        if not row["is_active"] or row["is_excluded"]:
            continue
        point = points[row["data_point_id"]]
        if row["dimension"] in totals:
            totals[row["dimension"]] += Decimal(row["max_points"])
        if point.value_type == ValueType.CHOICE and not any(
            o.is_active for o in point.answer_options
        ):
            problems.append(f"'{point.code}' is a choice data point without active answer options")
        has_question = any(
            q.is_active and q.language == "en" and q.channel == "any" for q in point.questions
        )
        if not has_question and (point.dimension != Dimension.PROFILE or row["is_required"]):
            warnings.append(f"'{point.code}' has no active English question for any channel")
    for dimension, total in totals.items():
        if total != DIMENSION_TOTAL:
            problems.append(
                f"{dimension} data points add up to {total.normalize()} points, not 100"
            )
    return {
        "ok": not problems,
        "programme_code": programme_code.strip().upper() if programme_code else None,
        "dimension_totals": totals,
        "problems": problems,
        "warnings": warnings,
    }
