"""Lead scoring (Step 20): score a lead, keep its history, rescore many.

    score_lead(...)    score one lead with the active scoring version of its programme (else
                       the default version). A lq.score_history row is written only when the
                       score or tier changed, or when asked for (manual, config_change). The
                       lead's current_score and current_tier follow the newest row.
    history(...)       the lead's score rows, newest first
    rescore_all(...)   every lead (not merged), e.g. after a new version was activated
    score_quietly(...) for the automatic runs (after a turn, after an analysis): in a
                       savepoint, so a scoring problem never breaks the caller

The engine (services/scoring/engine.py) does the arithmetic; this module only collects the
answers, facts and version from the database. The engine never changes the lead's status:
a Cold or Disqualified tier is advice for counsellors, not an action.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models import (
    AiAnalysis,
    AnswerOption,
    DataPoint,
    EmailEvent,
    Lead,
    Message,
    QualificationAnswer,
    ScoreHistory,
    ScoringConfig,
    Touchpoint,
)
from app.models.enums import ContentType, ScoreTrigger
from app.services import eligibility_service, qualification_service, scoring_config_service
from app.services.changes import audit
from app.services.scoring import engine as S
from app.services.scoring import facts as F

logger = logging.getLogger("app.scoring")

ALWAYS_SAVE = (ScoreTrigger.MANUAL, ScoreTrigger.CONFIG_CHANGE)
ANALYSIS_SOURCE = "conversation_analysis"


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Outcome:
    lead: Lead
    config: ScoringConfig | None
    result: S.Score | None
    row: ScoreHistory | None  # None = nothing changed (or no scoring version)
    reason: str

    @property
    def saved(self) -> bool:
        return self.row is not None


# ---------------------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------------------
def config_for(session: Session, programme_code: str | None) -> ScoringConfig | None:
    """The active version for the programme, else the default (programme_code NULL)."""
    if programme_code:
        config = scoring_config_service.active_config(session, programme_code)
        if config is not None:
            return config
    return scoring_config_service.active_config(session, None)


def version_of(config: ScoringConfig) -> S.Version:
    return S.Version(
        id=config.id,
        label=config.version_label,
        weights={k: Decimal(str(v)) for k, v in config.weights.items()},
        engagement_min=Decimal(str(config.engagement_min)),
        engagement_max=Decimal(str(config.engagement_max)),
        hot_min=Decimal(str(config.hot_min)),
        warm_min=Decimal(str(config.warm_min)),
        nurture_min=Decimal(str(config.nurture_min)),
        engagement_rules=tuple(
            S.Rule(r.code, r.description, r.condition or {}, points=Decimal(str(r.points)))
            for r in sorted(config.engagement_rules, key=lambda r: r.id or 0)
            if r.is_active
        ),
        override_rules=tuple(
            S.Rule(
                r.code,
                r.description,
                r.condition or {},
                effect=r.effect,
                tier=r.tier,
                priority=r.priority,
            )  # fmt: skip
            for r in config.override_rules
            if r.is_active
        ),
    )


def current_answers(session: Session, lead_id: uuid.UUID) -> dict[str, tuple]:
    """data point code -> (option code, option label, points, disqualifier, text)."""
    rows = session.execute(
        select(QualificationAnswer, DataPoint.code, AnswerOption)
        .join(DataPoint, DataPoint.id == QualificationAnswer.data_point_id)
        .outerjoin(AnswerOption, AnswerOption.id == QualificationAnswer.answer_option_id)
        .where(QualificationAnswer.lead_id == lead_id, QualificationAnswer.is_current.is_(True))
        .order_by(QualificationAnswer.captured_at.desc(), QualificationAnswer.id.desc())
    ).all()
    found: dict[str, tuple] = {}
    for answer, code, option in rows:
        if code in found:
            continue
        if option is not None:
            found[code] = (option.code, option.label, option.points, option.is_disqualifier, None)
        else:
            found[code] = (None, None, Decimal(0), False, answer.value_text)
    return found


def items_for(session: Session, lead: Lead, answers: dict[str, tuple]) -> list[S.Item]:
    items = []
    for row in qualification_service.effective_setup(session, lead.programme_code):
        if row["dimension"] not in S.DIMENSIONS or not row["is_active"] or row["is_excluded"]:
            continue
        option, label, points, disq, text = answers.get(row["code"], (None, None, 0, False, None))
        items.append(
            S.Item(
                code=row["code"],
                label=row["label"],
                dimension=row["dimension"],
                max_points=Decimal(str(row["max_points"] or 0)),
                option=option,
                answer=label or text,
                points=Decimal(str(points or 0)),
                disqualifier=bool(disq),
            )
        )
    return items


def eligibility_of(session: Session, lead: Lead):
    """(status, reason when not eligible) for the lead's programme, from the saved results."""
    if not lead.programme_code:
        return None, None
    for row in eligibility_service.current_results(session, lead.id):
        if row.programme_code == lead.programme_code:
            if row.status == "not_eligible":
                name = lead.programme.name if lead.programme else lead.programme_code
                return row.status, f"Not eligible for {name}"
            return row.status, None
    return None, None


def facts_for(session: Session, lead: Lead, answers: dict[str, tuple], eligibility, now):
    messages = [
        F.Msg(
            sender=m.sender,
            at=m.created_at,
            content=m.content or "",
            typed=m.content_type != ContentType.BUTTON,
            understood=(m.payload or {}).get("understood") or {},
        )
        for m in session.scalars(
            select(Message).where(Message.lead_id == lead.id).order_by(Message.id)
        )
    ]
    analysis = session.scalars(
        select(AiAnalysis)
        .where(
            AiAnalysis.lead_id == lead.id,
            AiAnalysis.extracted["source"].astext == ANALYSIS_SOURCE,
        )
        .order_by(AiAnalysis.id.desc())
        .limit(1)
    ).first()
    emailed = session.scalar(
        select(Touchpoint.id)
        .where(
            Touchpoint.lead_id == lead.id,
            Touchpoint.channel == "email",
            Touchpoint.direction == "outbound",
            Touchpoint.sent_at.is_not(None),
        )
        .limit(1)
    )
    clicks = None
    if emailed is not None:  # only leads we emailed have a click count (else: unknown)
        clicks = session.scalar(
            select(func.count(EmailEvent.id)).where(
                EmailEvent.lead_id == lead.id,
                EmailEvent.kind == "click",
                EmailEvent.counted.is_(True),
                EmailEvent.occurred_at >= now - timedelta(days=7),
            )
        )
    return F.compute(
        messages,
        now=now,
        email_clicks_7d=clicks,
        last_inbound_at=lead.last_inbound_at,
        last_two_way_at=lead.last_two_way_at,
        sentiment=analysis.sentiment if analysis else None,
        objections=list(analysis.objections or []) if analysis else None,
        close_reason=lead.close_reason,
        eligibility=eligibility,
        answers={code: a[0] for code, a in answers.items() if a[0]},
    )


def _changed(previous: ScoreHistory | None, result: S.Score) -> list[str]:
    """Labels of the scoring answers that differ from the previous row."""
    if previous is None:
        return []
    before = {
        i["data_point"]: i.get("option")
        for d in ((previous.breakdown or {}).get("dimensions") or {}).values()
        for i in d.get("items", [])
    }
    return [
        i["label"]
        for d in result.dimensions.values()
        for i in d["items"]
        if before.get(i["data_point"]) != i["option"]
    ]


def latest_row(session: Session, lead_id: uuid.UUID) -> ScoreHistory | None:
    return session.scalars(
        select(ScoreHistory)
        .where(ScoreHistory.lead_id == lead_id)
        .order_by(ScoreHistory.created_at.desc(), ScoreHistory.id.desc())
        .limit(1)
    ).first()


def history(session: Session, lead_id: uuid.UUID, limit: int = 50) -> list[ScoreHistory]:
    return list(
        session.scalars(
            select(ScoreHistory)
            .where(ScoreHistory.lead_id == lead_id)
            .order_by(ScoreHistory.created_at.desc(), ScoreHistory.id.desc())
            .limit(limit)
        )
    )


# ---------------------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------------------
def score_lead(
    session: Session,
    lead_id: uuid.UUID,
    *,
    trigger: str = ScoreTrigger.MANUAL,
    actor=None,
    now: datetime | None = None,
) -> Outcome:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise NotFoundError("Lead not found.")
    config = config_for(session, lead.programme_code)
    if config is None:
        return Outcome(lead, None, None, None, "No active scoring version.")
    version = version_of(config)
    answers = current_answers(session, lead.id)
    items = items_for(session, lead, answers)
    status, not_eligible = eligibility_of(session, lead)
    facts = facts_for(session, lead, answers, status, now or _now())
    result = S.score(items, facts, version, not_eligible=not_eligible)

    previous = latest_row(session, lead.id)
    same = (
        lead.current_score is not None
        and Decimal(str(lead.current_score)) == result.final
        and lead.current_tier == result.tier_final
    )
    reason = S.reason(result, _changed(previous, result))
    if same and trigger not in ALWAYS_SAVE:
        return Outcome(lead, config, result, None, reason)

    row = ScoreHistory(
        lead_id=lead.id,
        config_id=config.id,
        trigger=str(trigger),
        budget_score=result.part("budget"),
        authority_score=result.part("authority"),
        need_score=result.part("need"),
        timeline_score=result.part("timeline"),
        bant_score=result.bant,
        engagement_adj=result.engagement,
        final_score=result.final,
        tier_calculated=result.tier_calculated,
        tier_final=result.tier_final,
        overrides_applied=result.overrides_applied,
        breakdown=result.breakdown(version),
        reason=reason,
    )
    session.add(row)
    before = {
        "current_score": float(lead.current_score) if lead.current_score is not None else None,
        "current_tier": lead.current_tier,
    }
    lead.current_score = result.final
    lead.current_tier = result.tier_final
    session.flush()
    audit(
        session,
        "lead",
        lead.id,
        "score",
        actor,
        before=before,
        after={
            "current_score": float(result.final),
            "current_tier": result.tier_final,
            "score_history_id": row.id,
            "trigger": str(trigger),
            "version": config.version_label,
        },
    )
    return Outcome(lead, config, result, row, reason)


def score_quietly(session: Session, lead_id: uuid.UUID, *, trigger: str, actor=None) -> dict:
    """Automatic scoring: never breaks the caller (savepoint; problems are logged)."""
    try:
        with session.begin_nested():
            outcome = score_lead(session, lead_id, trigger=trigger, actor=actor)
    except Exception:  # noqa: BLE001 - logged; the caller's work is already saved
        logger.exception("Scoring failed for lead %s", lead_id)
        return {"error": "scoring failed, see the server log"}
    return summary(outcome)


def summary(outcome: Outcome) -> dict[str, Any]:
    r = outcome.result
    return {
        "saved": outcome.saved,
        "score": float(r.final) if r else None,
        "tier": r.tier_final if r else None,
        "version": outcome.config.version_label if outcome.config else None,
        "reason": outcome.reason,
    }


def rescore_all(
    session: Session, *, actor=None, programme_code: str | None = None
) -> dict[str, Any]:
    """Score every lead that is not merged (trigger config_change: a row for each)."""
    query = select(Lead.id).where(Lead.merged_into_lead_id.is_(None)).order_by(Lead.id)
    if programme_code:
        query = query.where(Lead.programme_code == programme_code)
    ids = list(session.scalars(query))
    counts: dict[str, int] = {"leads": len(ids), "scored": 0, "failed": 0}
    tiers: dict[str, int] = {}
    for lead_id in ids:
        try:
            with session.begin_nested():
                outcome = score_lead(
                    session, lead_id, trigger=ScoreTrigger.CONFIG_CHANGE, actor=actor
                )
        except Exception:  # noqa: BLE001 - one bad lead must not stop the others
            logger.exception("Rescore failed for lead %s", lead_id)
            counts["failed"] += 1
            continue
        if outcome.result is not None:
            counts["scored"] += 1
            tiers[outcome.result.tier_final] = tiers.get(outcome.result.tier_final, 0) + 1
    return {**counts, "tiers": tiers}
