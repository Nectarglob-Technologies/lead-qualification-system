"""CRM history and note analysis (Step 13).

For each lead: every CRM history entry gets a normalised disposition and the signals from its
note (rules first; the AI gateway reads notes the rules found nothing in, up to a cap per run).
The entries are then combined into one HistorySummary that the cleaning step (exclusions) and
the priority step use, and known answers are pre-filled as qualification answers
(source = crm_note, confidence at most 0.7, so the agent confirms them instead of skipping).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.errors import AIError
from app.ai.prompts import load_prompt
from app.models import (
    AiAnalysis,
    AnswerOption,
    CrmHistory,
    DataPoint,
    Lead,
    Programme,
    QualificationAnswer,
)
from app.models.enums import AnswerSource
from app.services import lead_rules as R
from app.services.note_signals import NoteSignals, normalise_disposition, rule_signals

logger = logging.getLogger("app.crm_analysis")
ANALYSIS_VERSION = 1
PREFILL_MAX_CONFIDENCE = Decimal("0.700")
DECISION_OPTIONS = {
    "parents": "parents",
    "self": "self",
    "self_with_family": "self_with_family",
    "employer": "employer_pending",
}


@dataclass
class AiBudget:
    """How many notes the AI may still read in this run."""

    remaining: int = R.MAX_AI_NOTES_PER_RUN
    used: int = 0
    errors: int = 0


@dataclass
class HistorySummary:
    latest_code: str = "unknown"
    latest_date: date | None = None
    group: str = "none"  # callback | objection | unreachable | none (for the priority)
    action: str = "standard outreach"
    exclude: str | None = None  # exclusion reason from the CRM
    suppress: str | None = None  # also add phone/email to the suppression list
    no_answer_total: int = 0
    skip_calls: bool = False
    next_callback: date | None = None
    crm_status: str | None = None
    signals: NoteSignals = field(default_factory=NoteSignals)
    entries: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "latest_disposition": self.latest_code,
            "latest_date": self.latest_date.isoformat() if self.latest_date else None,
            "group": self.group,
            "action": self.action,
            "exclude": self.exclude,
            "no_answer_total": self.no_answer_total,
            "skip_calls": self.skip_calls,
            "next_callback": self.next_callback.isoformat() if self.next_callback else None,
            "crm_status": self.crm_status,
            "signals": self.signals.model_dump(mode="json", exclude_defaults=True),
            "entries": self.entries,
        }


def _entry_date(entry: CrmHistory) -> date | None:
    return entry.occurred_at.date() if isinstance(entry.occurred_at, datetime) else None


def _read_with_ai(
    session: Session, lead: Lead, entry: CrmHistory, gateway, budget: AiBudget, today: date
) -> NoteSignals | None:
    if gateway is None or session is None or budget.remaining <= 0:
        return None
    prompt = load_prompt("note_signals")
    budget.remaining -= 1
    try:
        result = gateway.generate_structured(
            NoteSignals,
            prompt.render(today=today.isoformat(), note=entry.notes[:2000]),
            max_tokens=400,
            purpose="crm_note",
            prompt_ref=prompt.ref,
        )
    except AIError as error:
        budget.errors += 1
        logger.warning("AI could not read a CRM note (lead %s): %s", lead.id, error.kind)
        return None
    budget.used += 1
    signals = result.data
    signals.confidence = min(signals.confidence, 0.7)
    session.add(
        AiAnalysis(
            lead_id=lead.id,
            model=result.usage.model,
            extracted={
                "source": "crm_note",
                "crm_history_id": entry.id,
                "prompt": result.prompt,
                **signals.model_dump(mode="json"),
            },
            tokens_in=result.usage.tokens_in,
            tokens_out=result.usage.tokens_out,
            cost_inr=result.usage.cost_inr,
        )
    )
    return signals


def analyse_entry(
    session: Session, lead: Lead, entry: CrmHistory, today: date, gateway, budget: AiBudget
) -> dict[str, Any]:
    """Normalise one entry and read its note; stored in entry.extracted (cached on re-runs)."""
    cached = entry.extracted or {}
    if cached.get("version") == ANALYSIS_VERSION and cached.get("note") == (entry.notes or ""):
        return cached
    code, count = normalise_disposition(entry.disposition)
    signals = rule_signals(entry.notes, today)
    reader = "rules"
    if entry.notes and not signals.found_anything():
        ai = _read_with_ai(session, lead, entry, gateway, budget, today)
        if ai is not None:
            signals, reader = ai, "ai"
    raw = entry.raw or {}
    extracted = {
        "version": ANALYSIS_VERSION,
        "note": entry.notes or "",
        "disposition_code": code,
        "count": count,
        "read_by": reader if entry.notes else None,
        "signals": signals.model_dump(mode="json", exclude_defaults=True),
        "crm_status": raw.get("crm_status"),
        "next_callback": raw.get("next_callback"),
    }
    entry.extracted = extracted
    return extracted


def summarise(
    lead: Lead,
    today: date,
    gateway=None,
    budget: AiBudget | None = None,
    session: Session | None = None,
) -> HistorySummary:
    """Combine all CRM history of a lead (its own and merged duplicates')."""
    budget = budget or AiBudget(remaining=0)
    summary = HistorySummary()
    rows = (
        session.scalars(select(CrmHistory).where(CrmHistory.lead_id == lead.id)).all()
        if session is not None
        else lead.crm_history
    )
    entries = sorted(rows, key=lambda e: (_entry_date(e) or date.min, e.id or 0))
    merged = NoteSignals(confidence=0.7)
    for entry in entries:
        data = analyse_entry(session, lead, entry, today, gateway, budget)
        summary.entries += 1
        code = data.get("disposition_code", "unknown")
        if code in ("no_answer", "not_reachable"):
            summary.no_answer_total += max(int(data.get("count") or 1), 1)
        if code != "unknown":
            summary.latest_code, summary.latest_date = code, _entry_date(entry)
        if code in ("dnd", "enrolled"):  # these apply whatever happened later
            summary.exclude = summary.exclude or R.DISPOSITION_ACTIONS[code]["exclude"]
            summary.suppress = summary.suppress or R.DISPOSITION_ACTIONS[code].get("suppress")
        status = (data.get("crm_status") or "").strip().lower()
        if status:
            summary.crm_status = status
        callback = data.get("next_callback")
        if callback:
            day = date.fromisoformat(callback)
            if summary.next_callback is None or day > summary.next_callback:
                summary.next_callback = day
        merged = _merge(merged, NoteSignals(**data.get("signals", {})))

    action = R.DISPOSITION_ACTIONS.get(summary.latest_code, R.DISPOSITION_ACTIONS["unknown"])
    summary.group, summary.action = action["group"], action["action"]
    exclude = action.get("exclude")
    old_refusal = summary.latest_date is not None and (
        (today - summary.latest_date).days > R.NOT_INTERESTED_RECENT_DAYS
    )
    if summary.latest_code == "not_interested" and old_refusal:
        exclude, summary.group, summary.action = None, "none", "contact again (old refusal)"
    summary.exclude = summary.exclude or exclude
    summary.suppress = summary.suppress or action.get("suppress")
    if summary.crm_status in R.ENROLLED_STATUSES:
        summary.exclude = summary.exclude or "enrolled"
    if merged.opt_out:
        summary.exclude, summary.suppress = "opted_out", "opted_out"
    summary.skip_calls = summary.no_answer_total >= R.UNREACHABLE_SKIP_CALLS_AFTER
    if summary.skip_calls:
        summary.action = "skip calls: WhatsApp and SMS"
    summary.signals = merged
    return summary


def _merge(old: NoteSignals, new: NoteSignals) -> NoteSignals:
    data = old.model_dump()
    for key, value in new.model_dump().items():
        if key == "comparing_institutes":
            data[key] = list(dict.fromkeys([*data[key], *value]))
        elif isinstance(value, bool):
            data[key] = data[key] or value
        elif value is not None and key != "confidence":
            data[key] = value
    data["confidence"] = min(old.confidence, new.confidence)
    return NoteSignals(**data)


# ---------------------------------------------------------------------------
# Pre-filled answers
# ---------------------------------------------------------------------------
def _fee_option(session: Session, lead: Lead, budget_inr: int) -> str | None:
    """Compare the budget with the matched programme's fee. Unknown programme or fee: no
    option (the budget amount is still saved, and the agent asks)."""
    if not lead.programme_code:
        return None
    programme = session.get(Programme, lead.programme_code)
    if programme is None or programme.total_fee_inr is None:
        return None
    return "full_fee" if Decimal(budget_inr) >= programme.total_fee_inr else "loan"


def prefill_answers(session: Session, lead: Lead, signals: NoteSignals) -> list[str]:
    """Save what the notes already answer. Never overwrites answers from other sources."""
    wanted: dict[str, dict[str, Any]] = {}
    if signals.decision_maker:
        wanted["decision_maker"] = {"option": DECISION_OPTIONS[signals.decision_maker]}
    if signals.budget_inr is not None:
        wanted["fee_fit"] = {
            "option": _fee_option(session, lead, signals.budget_inr),
            "value_number": Decimal(signals.budget_inr),
        }
    if signals.preferred_contact_time:
        wanted["preferred_contact_time"] = {"value_text": signals.preferred_contact_time}
    if not wanted:
        return []
    points = {
        p.code: p for p in session.scalars(select(DataPoint).where(DataPoint.code.in_(wanted)))
    }
    current = {
        a.data_point_id: a
        for a in session.scalars(
            select(QualificationAnswer).where(
                QualificationAnswer.lead_id == lead.id, QualificationAnswer.is_current.is_(True)
            )
        )
    }
    confidence = min(Decimal(str(round(signals.confidence, 3))), PREFILL_MAX_CONFIDENCE)
    saved = []
    for code, value in wanted.items():
        point = points.get(code)
        if point is None or not point.is_active:
            continue
        option_id = None
        if value.get("option"):
            option_id = session.scalar(
                select(AnswerOption.id).where(
                    AnswerOption.data_point_id == point.id, AnswerOption.code == value["option"]
                )
            )
        existing = current.get(point.id)
        if existing is not None and existing.source != AnswerSource.CRM_NOTE:
            continue  # the student or a counsellor already answered
        target = existing or QualificationAnswer(
            lead_id=lead.id, data_point_id=point.id, source=AnswerSource.CRM_NOTE, is_current=True
        )
        target.answer_option_id = option_id
        target.value_text = value.get("value_text")
        target.value_number = value.get("value_number")
        target.confidence = confidence
        if existing is None:
            session.add(target)
        saved.append(code)
    return saved
