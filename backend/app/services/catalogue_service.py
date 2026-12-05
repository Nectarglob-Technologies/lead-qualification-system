"""Programme catalogue (Step 7): programmes, eligibility rules, intakes and offers.

Rules kept here (on top of the database's own checks):
* programme codes are uppercase letters, digits and dashes, and never change;
* nothing is deleted except an eligibility rule: programmes and offers are deactivated,
  intakes are closed;
* every alias belongs to at most one ACTIVE programme, so course matching (Step 14) is never
  ambiguous;
* the EMI cannot be above the total fee; an intake deadline is on or before its start date;
  an offer ends on or after it starts;
* intake names are unique per programme, also for "all programmes" intakes (the database's
  UNIQUE rule treats empty programme codes as all different, so it cannot check those).

Every change is written to lq.audit_log. Functions flush; the caller commits.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models import Intake, Offer, Programme, ProgrammeEligibilityRule, StaffUser
from app.models.enums import ActorType
from app.services.audit import record_audit

PROGRAMME_FIELDS = (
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
ELIGIBILITY_FIELDS = (
    "min_qualification",
    "min_graduation_pct",
    "min_work_experience_years",
    "min_age",
    "other_rules",
    "notes",
)
INTAKE_FIELDS = ("programme_code", "name", "starts_on", "application_deadline", "is_open")
OFFER_FIELDS = (
    "programme_code",
    "title",
    "description",
    "terms",
    "valid_from",
    "valid_to",
    "is_active",
)

IST = timezone(timedelta(hours=5, minutes=30))  # fixed offset: no tzdata needed on Windows


def today_in_india(now: datetime | None = None) -> date:
    """Offers and deadlines are dated in India time."""
    return (now or datetime.now(UTC)).astimezone(IST).date()


_CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,49}$")
_OFFER_CODE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,59}$")
_SPACES = re.compile(r"\s+")


# ---------------------------------------------------------------------------
# Field rules (used by the request schemas and the CSV import)
# ---------------------------------------------------------------------------
def normalise_code(value: str) -> str:
    """' nvu-omba ' -> 'NVU-OMBA'. Letters, digits and dashes, 2-50 characters."""
    code = str(value).strip().upper()
    if not _CODE.match(code):
        raise ValueError(
            f"'{value}' is not a valid programme code "
            "(2-50 letters, digits and dashes, e.g. NVU-OMBA)"
        )
    return code


def normalise_offer_code(value: str) -> str:
    """' Early_Bird_Jan27 ' -> 'early_bird_jan27'."""
    code = str(value).strip().lower()
    if not _OFFER_CODE.match(code):
        raise ValueError(
            f"'{value}' is not a valid offer code "
            "(2-60 letters, digits, _ and -, e.g. early_bird_jan27)"
        )
    return code


def tidy_text(value: Any) -> str | None:
    """Trim and collapse inner spaces; empty -> None."""
    if value is None:
        return None
    text = _SPACES.sub(" ", str(value)).strip()
    return text or None


def normalise_aliases(values: Iterable[str]) -> list[str]:
    """[' MBA  Online ', 'mba online'] -> ['mba online']. Lowercase, single spaces."""
    result: list[str] = []
    for raw in values:
        alias = tidy_text(raw)
        if alias is None:
            raise ValueError("aliases cannot be empty")
        alias = alias.lower()
        if len(alias) > 100:
            raise ValueError(f"alias '{alias[:20]}...' is longer than 100 characters")
        if alias not in result:
            result.append(alias)
    return result


def tidy_list(values: Iterable[str], label: str) -> list[str]:
    """Trim, collapse spaces, drop exact duplicates (case kept), no empty items."""
    result: list[str] = []
    for raw in values:
        item = tidy_text(raw)
        if item is None:
            raise ValueError(f"{label} cannot contain empty items")
        if item not in result:
            result.append(item)
    return result


def check_fees(total: Decimal | None, emi: Decimal | None) -> None:
    if total is not None and emi is not None and emi > total:
        raise ValueError("the EMI cannot be higher than the total fee")


def check_dates(start: date | None, end: date | None, message: str) -> None:
    if start is not None and end is not None and end < start:
        raise ValueError(message)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _plain(value: Any) -> Any:
    return list(value) if isinstance(value, list | tuple) else value


def _snapshot(obj: Any, fields: Iterable[str]) -> dict[str, Any]:
    return {field: _plain(getattr(obj, field)) for field in fields}


def _changed(obj: Any, changes: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in changes.items() if _plain(getattr(obj, k)) != v}


def _audit(session: Session, entity: str, entity_id: Any, action: str, actor, **data) -> None:
    record_audit(
        session,
        entity=entity,
        entity_id=entity_id,
        action=action,
        actor_id=actor.id if actor else None,
        actor_type=ActorType.USER if actor else ActorType.SYSTEM,
        **data,
    )


def _bad(error: ValueError) -> BadRequestError:
    return BadRequestError(str(error)[:1].upper() + str(error)[1:] + ".")


# ---------------------------------------------------------------------------
# Programmes
# ---------------------------------------------------------------------------
def get_programme(session: Session, code: str) -> Programme:
    programme = session.get(Programme, code.strip().upper())
    if programme is None:
        raise NotFoundError(f"Programme '{code}' was not found.")
    return programme


def alias_owners(
    session: Session, aliases: list[str], exclude_codes: Iterable[str] = ()
) -> dict[str, str]:
    """{alias: programme code} for aliases already used by another ACTIVE programme."""
    if not aliases:
        return {}
    stmt = select(Programme.code, Programme.aliases).where(
        Programme.is_active.is_(True), Programme.aliases.overlap(aliases)
    )
    excluded = list(exclude_codes)
    if excluded:
        stmt = stmt.where(Programme.code.not_in(excluded))
    owners: dict[str, str] = {}
    for code, used in session.execute(stmt):
        for alias in used:
            if alias in aliases:
                owners.setdefault(alias, code)
    return owners


def _check_aliases(session: Session, aliases: list[str], code: str) -> None:
    owners = alias_owners(session, aliases, exclude_codes=[code])
    if owners:
        listing = ", ".join(f"'{a}' ({c})" for a, c in sorted(owners.items()))
        raise ConflictError(
            f"These aliases already belong to another active programme: {listing}.",
            details=[{"field": "aliases", "alias": a, "programme": c} for a, c in owners.items()],
        )


def create_programme(
    session: Session,
    code: str,
    data: Mapping[str, Any],
    actor: StaffUser | None,
    *,
    is_active: bool = True,
    check_aliases: bool = True,
) -> Programme:
    if session.get(Programme, code) is not None:
        raise ConflictError(f"Programme '{code}' already exists.")
    try:
        check_fees(data.get("total_fee_inr"), data.get("emi_from_inr"))
    except ValueError as error:
        raise _bad(error) from error
    if check_aliases and is_active:
        _check_aliases(session, list(data.get("aliases") or []), code)
    programme = Programme(
        code=code, is_active=is_active, created_by=actor.id if actor else None, **dict(data)
    )
    session.add(programme)
    session.flush()
    after = {"code": code, "is_active": is_active, **_snapshot(programme, data)}
    _audit(session, "programme", code, "create", actor, after=after)
    return programme


def update_programme(
    session: Session,
    programme: Programme,
    changes: Mapping[str, Any],
    actor: StaffUser | None,
    *,
    check_aliases: bool = True,
) -> dict[str, Any]:
    """Apply only fields that really change. Returns them (empty = nothing changed)."""
    unknown = set(changes) - set(PROGRAMME_FIELDS)
    if unknown:
        raise BadRequestError(f"These fields cannot be changed here: {', '.join(sorted(unknown))}.")
    changed = _changed(programme, changes)
    if not changed:
        return {}
    try:
        check_fees(
            changed.get("total_fee_inr", programme.total_fee_inr),
            changed.get("emi_from_inr", programme.emi_from_inr),
        )
    except ValueError as error:
        raise _bad(error) from error
    if check_aliases and "aliases" in changed and programme.is_active:
        _check_aliases(session, changed["aliases"], programme.code)
    before = _snapshot(programme, changed)
    for field, value in changed.items():
        setattr(programme, field, value)
    session.flush()
    _audit(
        session,
        "programme",
        programme.code,
        "update",
        actor,
        before=before,
        after=_snapshot(programme, changed),
    )
    return changed


def set_programme_active(
    session: Session,
    programme: Programme,
    active: bool,
    actor: StaffUser | None,
    *,
    check_aliases: bool = True,
) -> Programme:
    if programme.is_active == active:
        return programme
    if active and check_aliases:
        _check_aliases(session, list(programme.aliases), programme.code)
    programme.is_active = active
    session.flush()
    _audit(
        session,
        "programme",
        programme.code,
        "activate" if active else "deactivate",
        actor,
        before={"is_active": not active},
        after={"is_active": active},
    )
    return programme


# ---------------------------------------------------------------------------
# Eligibility rule (one per programme)
# ---------------------------------------------------------------------------
def put_eligibility(
    session: Session, programme: Programme, data: Mapping[str, Any], actor: StaffUser | None
) -> tuple[ProgrammeEligibilityRule, bool]:
    """Create or replace the rule. Fields not given become empty. Returns (rule, changed)."""
    values = {field: data.get(field) for field in ELIGIBILITY_FIELDS}
    if values["other_rules"] is None:
        values["other_rules"] = {}
    rule = programme.eligibility_rule
    if rule is None:
        rule = ProgrammeEligibilityRule(programme_code=programme.code, **values)
        programme.eligibility_rule = rule
        session.flush()
        _audit(
            session,
            "programme_eligibility_rule",
            programme.code,
            "create",
            actor,
            after=_snapshot(rule, ELIGIBILITY_FIELDS),
        )
        return rule, True
    changed = _changed(rule, values)
    if not changed:
        return rule, False
    before = _snapshot(rule, changed)
    for field, value in changed.items():
        setattr(rule, field, value)
    session.flush()
    _audit(
        session,
        "programme_eligibility_rule",
        programme.code,
        "update",
        actor,
        before=before,
        after=_snapshot(rule, changed),
    )
    return rule, True


def delete_eligibility(session: Session, programme: Programme, actor: StaffUser | None) -> bool:
    rule = programme.eligibility_rule
    if rule is None:
        return False
    before = _snapshot(rule, ELIGIBILITY_FIELDS)
    programme.eligibility_rule = None  # delete-orphan: the rule row is deleted on flush
    session.flush()
    _audit(session, "programme_eligibility_rule", programme.code, "delete", actor, before=before)
    return True


# ---------------------------------------------------------------------------
# Intakes
# ---------------------------------------------------------------------------
def _check_programme_exists(session: Session, code: str | None) -> None:
    if code is not None and session.get(Programme, code) is None:
        raise BadRequestError(f"Programme '{code}' was not found.")


def get_intake(session: Session, intake_id: int) -> Intake:
    intake = session.get(Intake, intake_id)
    if intake is None:
        raise NotFoundError("Intake not found.")
    return intake


def _check_intake_name(session: Session, code: str | None, name: str, own_id: int | None) -> None:
    stmt = select(Intake.id).where(
        Intake.programme_code.is_not_distinct_from(code),
        func.lower(Intake.name) == name.lower(),
    )
    if own_id is not None:
        stmt = stmt.where(Intake.id != own_id)
    if session.scalar(stmt.limit(1)) is not None:
        scope = f"programme {code}" if code else "all programmes"
        raise ConflictError(f"An intake named '{name}' already exists for {scope}.")


def intake_query(
    *, programme: str | None = None, open_: bool | None = None, include_general: bool = True
):
    stmt = select(Intake).order_by(Intake.starts_on, Intake.id)
    if programme:
        code = programme.strip().upper()
        if include_general:
            stmt = stmt.where(Intake.programme_code.is_(None) | (Intake.programme_code == code))
        else:
            stmt = stmt.where(Intake.programme_code == code)
    if open_ is not None:
        stmt = stmt.where(Intake.is_open.is_(open_))
    return stmt


def create_intake(session: Session, data: Mapping[str, Any], actor: StaffUser | None) -> Intake:
    values = {field: data.get(field) for field in INTAKE_FIELDS}
    if values["is_open"] is None:
        values["is_open"] = True
    _check_programme_exists(session, values["programme_code"])
    try:
        check_dates(
            values["application_deadline"],
            values["starts_on"],
            "the application deadline must be on or before the start date",
        )
    except ValueError as error:
        raise _bad(error) from error
    _check_intake_name(session, values["programme_code"], values["name"], None)
    intake = Intake(**values)
    session.add(intake)
    session.flush()
    _audit(session, "intake", intake.id, "create", actor, after=_snapshot(intake, INTAKE_FIELDS))
    return intake


def update_intake(
    session: Session, intake: Intake, changes: Mapping[str, Any], actor: StaffUser | None
) -> Intake:
    changed = _changed(intake, changes)
    if not changed:
        return intake
    merged = {**_snapshot(intake, INTAKE_FIELDS), **changed}
    if "programme_code" in changed:
        _check_programme_exists(session, merged["programme_code"])
    try:
        check_dates(
            merged["application_deadline"],
            merged["starts_on"],
            "the application deadline must be on or before the start date",
        )
    except ValueError as error:
        raise _bad(error) from error
    if "name" in changed or "programme_code" in changed:
        _check_intake_name(session, merged["programme_code"], merged["name"], intake.id)
    before = _snapshot(intake, changed)
    for field, value in changed.items():
        setattr(intake, field, value)
    session.flush()
    _audit(
        session,
        "intake",
        intake.id,
        "update",
        actor,
        before=before,
        after=_snapshot(intake, changed),
    )
    return intake


# ---------------------------------------------------------------------------
# Offers
# ---------------------------------------------------------------------------
def get_offer(session: Session, offer_id: int) -> Offer:
    offer = session.get(Offer, offer_id)
    if offer is None:
        raise NotFoundError("Offer not found.")
    return offer


def offer_query(
    *,
    programme: str | None = None,
    current_on: date | None = None,
    active: bool | None = None,
    include_general: bool = True,
):
    """Offers, optionally only those valid on `current_on` (active and inside their dates)."""
    stmt = select(Offer).order_by(Offer.valid_to.nulls_last(), Offer.id)
    if programme:
        code = programme.strip().upper()
        if include_general:
            stmt = stmt.where(Offer.programme_code.is_(None) | (Offer.programme_code == code))
        else:
            stmt = stmt.where(Offer.programme_code == code)
    if active is not None:
        stmt = stmt.where(Offer.is_active.is_(active))
    if current_on is not None:
        stmt = stmt.where(
            Offer.is_active.is_(True),
            Offer.valid_from.is_(None) | (Offer.valid_from <= current_on),
            Offer.valid_to.is_(None) | (Offer.valid_to >= current_on),
        )
    return stmt


def current_offers(session: Session, programme_code: str, today: date) -> list[Offer]:
    return list(session.scalars(offer_query(programme=programme_code, current_on=today)))


def create_offer(
    session: Session, code: str, data: Mapping[str, Any], actor: StaffUser | None
) -> Offer:
    values = {field: data.get(field) for field in OFFER_FIELDS}
    if values["is_active"] is None:
        values["is_active"] = True
    if session.scalar(select(Offer.id).where(Offer.code == code)) is not None:
        raise ConflictError(f"An offer with code '{code}' already exists.")
    _check_programme_exists(session, values["programme_code"])
    try:
        check_dates(
            values["valid_from"],
            values["valid_to"],
            "the offer must end on or after the day it starts",
        )
    except ValueError as error:
        raise _bad(error) from error
    offer = Offer(code=code, **values)
    session.add(offer)
    session.flush()
    _audit(
        session,
        "offer",
        offer.id,
        "create",
        actor,
        after={"code": code, **_snapshot(offer, OFFER_FIELDS)},
    )
    return offer


def update_offer(
    session: Session, offer: Offer, changes: Mapping[str, Any], actor: StaffUser | None
) -> Offer:
    changed = _changed(offer, changes)
    if not changed:
        return offer
    merged = {**_snapshot(offer, OFFER_FIELDS), **changed}
    if "programme_code" in changed:
        _check_programme_exists(session, merged["programme_code"])
    try:
        check_dates(
            merged["valid_from"],
            merged["valid_to"],
            "the offer must end on or after the day it starts",
        )
    except ValueError as error:
        raise _bad(error) from error
    before = _snapshot(offer, changed)
    for field, value in changed.items():
        setattr(offer, field, value)
    session.flush()
    _audit(
        session, "offer", offer.id, "update", actor, before=before, after=_snapshot(offer, changed)
    )
    return offer
