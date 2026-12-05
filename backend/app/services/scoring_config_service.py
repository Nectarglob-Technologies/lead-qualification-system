"""Scoring rules and versions (Step 9): weights, engagement limits, tier cut-offs, engagement and
override rules, each set kept as a numbered version.

Life of a version (one "scope" = one programme, or the default for all programmes):

    draft  --activate-->  active  --(another version activated)-->  retired
                                    retired --activate (= roll back)--> active again

* only drafts can be edited (and deleted, if never used); active and retired versions are frozen,
  so every score in lq.score_history can always be explained by the exact rules that made it;
* a new draft can start as a copy of any version (including its rules);
* activating checks the version (weights add up to 100%, tiers in order, rules well formed,
  qualification setup consistent) and retires the scope's current active version in the same
  transaction: there is always at most one active version per scope;
* every step is in lq.audit_log.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models import (
    EngagementRule,
    OverrideRule,
    Programme,
    ScoreHistory,
    ScoringConfig,
    StaffUser,
)
from app.models.enums import ConfigStatus, OverrideEffect
from app.services import qualification_service
from app.services.changes import apply_changes, audit, changed_fields, snapshot
from app.services.rule_conditions import condition_problems

CONFIG_FIELDS = (
    "weight_budget",
    "weight_authority",
    "weight_need",
    "weight_timeline",
    "engagement_min",
    "engagement_max",
    "hot_min",
    "warm_min",
    "nurture_min",
    "score_band_size",
    "notes",
)
WEIGHTS = ("weight_budget", "weight_authority", "weight_need", "weight_timeline")
ENGAGEMENT_FIELDS = ("description", "condition", "points", "is_active")
OVERRIDE_FIELDS = ("description", "condition", "effect", "tier", "priority", "is_active")
ONE = Decimal("1.000")
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,29}$")
_RULE_CODE = re.compile(r"^[a-z][a-z0-9_]{1,49}$")


def normalise_rule_code(value: str) -> str:
    code = str(value).strip().lower()
    if not _RULE_CODE.match(code):
        raise ValueError("code must be 2-50 lowercase letters, digits or _ (e.g. fast_reply)")
    return code


def normalise_version_label(value: str) -> str:
    label = str(value).strip()
    if not _VERSION.match(label):
        raise ValueError("version_label must be 1-30 letters, digits, '.', '_' or '-' (e.g. v2)")
    return label


def _now() -> datetime:
    return datetime.now(UTC)


def _bad(message: str, details: Any = None) -> BadRequestError:
    return BadRequestError(message[:1].upper() + message[1:] + ".", details=details)


# ---------------------------------------------------------------------------
# Value checks (shared by save and activate)
# ---------------------------------------------------------------------------
def value_problems(values: Mapping[str, Any]) -> list[str]:
    """Problems with weights, engagement limits and tiers (the database also checks some)."""
    problems = []
    total = sum((Decimal(values[w]) for w in WEIGHTS), Decimal(0))
    if total.quantize(Decimal("0.001")) != ONE:
        percent = (total * 100).normalize()
        problems.append(f"the four weights must add up to 100%, they add up to {percent}%")
    if not Decimal(values["engagement_min"]) <= 0 <= Decimal(values["engagement_max"]):
        problems.append("engagement_min must be 0 or less and engagement_max 0 or more")
    hot, warm, nurture = (Decimal(values[k]) for k in ("hot_min", "warm_min", "nurture_min"))
    if not (hot > warm > nurture >= 0 and hot <= 100):
        problems.append("tiers must be in order: 100 >= hot_min > warm_min > nurture_min >= 0")
    return problems


def _check_values(values: Mapping[str, Any]) -> None:
    problems = value_problems(values)
    if problems:
        raise _bad(problems[0], details=problems)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def config_query(*, programme: str | None = None, status: str | None = None, default_only=False):
    stmt = select(ScoringConfig).order_by(
        ScoringConfig.programme_code.nulls_first(), ScoringConfig.id.desc()
    )
    if default_only:
        stmt = stmt.where(ScoringConfig.programme_code.is_(None))
    elif programme:
        stmt = stmt.where(ScoringConfig.programme_code == programme.strip().upper())
    if status:
        stmt = stmt.where(ScoringConfig.status == status)
    return stmt


def get_config(session: Session, config_id: int) -> ScoringConfig:
    config = session.scalars(
        select(ScoringConfig)
        .where(ScoringConfig.id == config_id)
        .options(
            selectinload(ScoringConfig.engagement_rules),
            selectinload(ScoringConfig.override_rules),
        )
    ).first()
    if config is None:
        raise NotFoundError("Scoring version not found.")
    return config


def _scope_filter(programme_code: str | None):
    if programme_code is None:
        return ScoringConfig.programme_code.is_(None)
    return ScoringConfig.programme_code == programme_code


def active_config(session: Session, programme_code: str | None) -> ScoringConfig | None:
    return session.scalars(
        select(ScoringConfig).where(
            _scope_filter(programme_code), ScoringConfig.status == ConfigStatus.ACTIVE
        )
    ).first()


def _next_label(session: Session, programme_code: str | None) -> str:
    labels = session.scalars(
        select(ScoringConfig.version_label).where(_scope_filter(programme_code))
    ).all()
    numbers = [int(m.group(1)) for label in labels if (m := re.fullmatch(r"v(\d+)", label))]
    return f"v{max(numbers, default=0) + 1}"


def _require_draft(config: ScoringConfig) -> None:
    if config.status != ConfigStatus.DRAFT:
        raise ConflictError(
            f"Version {config.version_label} is {config.status} and cannot be changed. "
            "Create a new draft (copy_from) instead."
        )


# ---------------------------------------------------------------------------
# Drafts
# ---------------------------------------------------------------------------
def create_draft(
    session: Session,
    *,
    programme_code: str | None,
    version_label: str | None,
    copy_from: int | None,
    values: Mapping[str, Any],
    actor: StaffUser | None,
) -> ScoringConfig:
    """New draft. With copy_from: starts from that version's values and rules; `values` then
    override individual fields."""
    if programme_code is not None and session.get(Programme, programme_code) is None:
        raise _bad(f"programme '{programme_code}' was not found")
    label = version_label or _next_label(session, programme_code)
    exists = session.scalar(
        select(ScoringConfig.id).where(
            _scope_filter(programme_code), ScoringConfig.version_label == label
        )
    )
    if exists is not None:
        scope = programme_code or "the default"
        raise ConflictError(f"Version '{label}' already exists for {scope}.")

    source = get_config(session, copy_from) if copy_from is not None else None
    data: dict[str, Any] = snapshot(source, CONFIG_FIELDS) if source else {}
    data.update({k: v for k, v in values.items() if v is not None or k == "notes"})
    missing = [field for field in WEIGHTS if data.get(field) is None]
    if missing:
        raise _bad(f"give all four weights (or copy_from a version); missing: {', '.join(missing)}")
    defaults = {
        "engagement_min": Decimal(-15),
        "engagement_max": Decimal(10),
        "hot_min": Decimal(75),
        "warm_min": Decimal(50),
        "nurture_min": Decimal(25),
        "score_band_size": 5,
    }
    for key, value in defaults.items():
        data.setdefault(key, value)
        if data[key] is None:
            data[key] = value
    _check_values(data)

    config = ScoringConfig(
        version_label=label,
        programme_code=programme_code,
        status=ConfigStatus.DRAFT,
        created_by=actor.id if actor else None,
        **data,
    )
    if source is not None:
        config.engagement_rules = [
            EngagementRule(code=r.code, **snapshot(r, ENGAGEMENT_FIELDS))
            for r in source.engagement_rules
        ]
        config.override_rules = [
            OverrideRule(code=r.code, **snapshot(r, OVERRIDE_FIELDS)) for r in source.override_rules
        ]
    session.add(config)
    session.flush()
    audit(
        session,
        "scoring_config",
        config.id,
        "create",
        actor,
        after={
            "version_label": label,
            "programme_code": programme_code,
            "copied_from": copy_from,
            **snapshot(config, CONFIG_FIELDS),
        },
    )
    return config


def update_draft(
    session: Session, config: ScoringConfig, changes: Mapping[str, Any], actor
) -> ScoringConfig:
    _require_draft(config)
    changed = changed_fields(config, changes)
    if not changed:
        return config
    _check_values({**snapshot(config, CONFIG_FIELDS), **changed})
    before = apply_changes(config, changed)
    session.flush()
    audit(
        session,
        "scoring_config",
        config.id,
        "update",
        actor,
        before=before,
        after=snapshot(config, changed),
    )
    return config


def delete_draft(session: Session, config: ScoringConfig, actor) -> None:
    _require_draft(config)
    used = session.scalar(
        select(func.count()).select_from(ScoreHistory).where(ScoreHistory.config_id == config.id)
    )
    if used:
        raise ConflictError("This version has been used for scores and cannot be deleted.")
    before = {"version_label": config.version_label, **snapshot(config, CONFIG_FIELDS)}
    session.delete(config)
    session.flush()
    audit(session, "scoring_config", config.id, "delete", actor, before=before)


# ---------------------------------------------------------------------------
# Engagement and override rules (drafts only)
# ---------------------------------------------------------------------------
def _check_condition(condition: Any) -> None:
    problems = condition_problems(condition)
    if problems:
        raise _bad(problems[0], details=problems)


def _check_override(values: Mapping[str, Any]) -> None:
    effect, tier = values["effect"], values.get("tier")
    if effect == OverrideEffect.CLOSE and tier is not None:
        raise _bad("a 'close' rule has no tier")
    if effect != OverrideEffect.CLOSE and tier is None:
        raise _bad(f"a '{effect}' rule needs a tier")


def _rule_list(config: ScoringConfig, kind: str) -> list:
    return config.engagement_rules if kind == "engagement" else config.override_rules


def add_rule(
    session: Session, config: ScoringConfig, kind: str, code: str, data: Mapping[str, Any], actor
):
    _require_draft(config)
    rules = _rule_list(config, kind)
    if any(r.code == code for r in rules):
        raise ConflictError(f"Version {config.version_label} already has a {kind} rule '{code}'.")
    values = dict(data)
    _check_condition(values["condition"])
    if kind == "override":
        values.setdefault("priority", 100)
        _check_override(values)
        rule = OverrideRule(code=code, **values)
    else:
        rule = EngagementRule(code=code, **values)
    rules.append(rule)
    session.flush()
    audit(
        session,
        f"{kind}_rule",
        rule.id,
        "create",
        actor,
        after={"config_id": config.id, "code": code, **values},
    )
    return rule


def get_rule(config: ScoringConfig, kind: str, rule_id: int):
    for rule in _rule_list(config, kind):
        if rule.id == rule_id:
            return rule
    raise NotFoundError(f"{kind.capitalize()} rule not found in this version.")


def update_rule(session: Session, config: ScoringConfig, kind: str, rule, changes, actor):
    _require_draft(config)
    changed = changed_fields(rule, changes)
    if not changed:
        return rule
    if "condition" in changed:
        _check_condition(changed["condition"])
    if kind == "override":
        _check_override({**snapshot(rule, OVERRIDE_FIELDS), **changed})
    before = apply_changes(rule, changed)
    session.flush()
    audit(session, f"{kind}_rule", rule.id, "update", actor, before=before, after=changed)
    return rule


def delete_rule(session: Session, config: ScoringConfig, kind: str, rule, actor) -> None:
    _require_draft(config)
    fields = OVERRIDE_FIELDS if kind == "override" else ENGAGEMENT_FIELDS
    before = {"config_id": config.id, "code": rule.code, **snapshot(rule, fields)}
    _rule_list(config, kind).remove(rule)  # delete-orphan
    session.flush()
    audit(session, f"{kind}_rule", rule.id, "delete", actor, before=before)


# ---------------------------------------------------------------------------
# Validate, activate, roll back
# ---------------------------------------------------------------------------
def validate(session: Session, config: ScoringConfig) -> dict[str, Any]:
    problems = value_problems(snapshot(config, CONFIG_FIELDS))
    for rule in config.engagement_rules:
        problems += [
            f"engagement rule {rule.code}: {p}" for p in condition_problems(rule.condition)
        ]
        if rule.is_active and not config.engagement_min <= rule.points <= config.engagement_max:
            problems.append(
                f"engagement rule {rule.code}: {rule.points} points is outside "
                f"{config.engagement_min}..{config.engagement_max}"
            )
    for rule in config.override_rules:
        problems += [f"override rule {rule.code}: {p}" for p in condition_problems(rule.condition)]
    setup = qualification_service.setup_problems(session, config.programme_code)
    problems += [f"qualification setup: {p}" for p in setup["problems"]]
    return {"ok": not problems, "problems": problems, "warnings": setup["warnings"]}


def activate(session: Session, config: ScoringConfig, actor: StaffUser) -> ScoringConfig:
    """Activate a draft, or re-activate a retired version (roll back). Retires the current one."""
    if config.status == ConfigStatus.ACTIVE:
        return config
    report = validate(session, config)
    if not report["ok"]:
        raise _bad(
            f"version {config.version_label} cannot be activated: {report['problems'][0]}",
            details=report["problems"],
        )
    now = _now()
    previous = active_config(session, config.programme_code)
    if previous is not None:
        previous.status = ConfigStatus.RETIRED
        previous.retired_at = now
        session.flush()  # free the "one active per scope" slot before activating
        audit(
            session,
            "scoring_config",
            previous.id,
            "retire",
            actor,
            after={"replaced_by": config.version_label},
        )
    action = "rollback" if config.status == ConfigStatus.RETIRED else "activate"
    config.status = ConfigStatus.ACTIVE
    config.activated_at = now
    config.retired_at = None
    config.approved_by = actor.id
    session.flush()
    audit(
        session,
        "scoring_config",
        config.id,
        action,
        actor,
        after={
            "version_label": config.version_label,
            "replaced": previous.version_label if previous else None,
        },
    )
    return config


def rollback(session: Session, programme_code: str | None, actor: StaffUser) -> ScoringConfig:
    """Re-activate the version that was active before the current one."""
    previous = session.scalars(
        select(ScoringConfig)
        .where(_scope_filter(programme_code), ScoringConfig.status == ConfigStatus.RETIRED)
        .order_by(ScoringConfig.retired_at.desc().nulls_last(), ScoringConfig.id.desc())
    ).first()
    if previous is None:
        scope = programme_code or "the default"
        raise ConflictError(f"There is no earlier version to roll back to for {scope}.")
    return activate(session, get_config(session, previous.id), actor)
