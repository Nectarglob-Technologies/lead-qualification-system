"""Response analysis (Step 19): run it, save it, show it.

    analyse(...)          one analysis of a conversation: AI when available, else rules.
                          Saved as a new lq.ai_analysis row (source conversation_analysis):
                          summary, sentiment, objections (resolved or not), next best action,
                          and in `extracted` the key facts, answers filled, what was dropped.
    latest(...)           the newest analysis of a conversation

It runs when a conversation reaches a milestone (handed over, all questions asked, closed:
called by conversation_service) and on demand. Missed answers it finds are saved as normal
answers (source conversation, linked to the student message they were quoted from), only
where the answer was empty or unconfirmed. The next best action is advice: nothing happens
automatically. The handover note gets the summary.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.errors import AIError
from app.ai.prompts import load_prompt
from app.core.errors import NotFoundError
from app.models import AiAnalysis, Conversation, Lead, Message, QualificationAnswer
from app.models.enums import AnswerSource, ScoreTrigger
from app.services import scoring_service
from app.services.agent.state import AgentState
from app.services.analysis import logic as L
from app.services.catalogue_service import today_in_india
from app.services.changes import audit

logger = logging.getLogger("app.analysis")

PROMPT = "conversation_analysis"
SOURCE = "conversation_analysis"
MILESTONES = ("handover", "done", "closed")


def _first_name(lead: Lead) -> str | None:
    name = (lead.first_name or "").strip() or ((lead.full_name or "").strip().split() or [""])[0]
    return name.title() if name else None


def build_input(session: Session, conversation: Conversation, lead: Lead):
    """Everything the analysis reads, as plain data (plus the ids to save answers)."""
    from app.services import conversation_service  # imported here: it imports this module

    messages = list(
        session.scalars(
            select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
        )
    )
    lines = [
        L.Line(m.id, "student" if m.sender == "student" else "agent", m.content or "")
        for m in messages
        if m.content
    ]
    stopped = any(
        m.sender == "student"
        and ((m.payload or {}).get("understood") or {}).get("signal") == "stop"
        for m in messages
    )
    state = AgentState.from_dict(conversation.agent_state)
    stopped = stopped or state.closed_reason == "opted_out"
    setup, ids = conversation_service.build_setup(
        session, lead.programme_code, conversation.channel
    )
    known = conversation_service.load_known(session, lead.id)
    events = []
    for row in session.scalars(
        select(AiAnalysis)
        .where(
            AiAnalysis.conversation_id == conversation.id,
            AiAnalysis.extracted["source"].astext == "conversation_objection",
        )
        .order_by(AiAnalysis.id)
    ):
        data = row.extracted or {}
        if data.get("kind"):
            events.append((data["kind"], bool(data.get("repeated"))))
    data = L.AnalysisInput(
        lines=lines,
        setup=setup,
        known=known,
        state=state,
        name=_first_name(lead),
        stopped=stopped,
        objection_events=events,
    )
    return data, ids


def analyse(
    session: Session,
    conversation_id: int,
    *,
    gateway=None,
    trigger: str = "manual",
    actor=None,
    rescore: bool = True,
) -> AiAnalysis:
    """Analyse a conversation now. gateway=None = rules only (AI off). rescore: score the
    lead again afterwards (Step 20; the sentiment and open objections count)."""
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFoundError("Conversation not found.")
    lead = session.get(Lead, conversation.lead_id)
    data, ids = build_input(session, conversation, lead)

    result = L.by_rules(data)
    usage = None
    prompt_ref = None
    raw = None
    ai_status = "off" if gateway is None else "used"
    if gateway is not None and data.lines:
        prompt = load_prompt(PROMPT)
        prompt_ref = prompt.ref
        try:
            response = gateway.generate_structured(
                L.AiConversationAnalysis,
                prompt.render(**L.prompt_values(data, today_in_india().isoformat())),
                max_tokens=900,
                purpose="conversation_analysis",
                prompt_ref=prompt.ref,
            )
        except AIError as error:
            logger.warning("AI analysis failed (conversation %s): %s", conversation.id, error.kind)
            ai_status = f"failed: {error.kind}"
        else:
            usage = response.usage
            raw = response.data.model_dump(mode="json")
            result = L.check(response.data, data)

    saved = _save_answers(session, lead, ids, result.answers)
    row = AiAnalysis(
        lead_id=lead.id,
        conversation_id=conversation.id,
        model=usage.model if usage else "rules",
        extracted={
            "source": SOURCE,
            "trigger": trigger,
            "method": result.method,
            "ai": ai_status,
            "prompt": prompt_ref,
            "stage": data.state.stage,
            "messages": len(data.lines),
            "last_message_id": data.lines[-1].message_id if data.lines else None,
            "key_facts": result.key_facts,
            "answers_saved": saved,
            "dropped": result.dropped,
            "next_best_action_label": result.next_best_action_label,
            "raw": raw,
        },
        summary=result.summary,
        sentiment=result.sentiment,
        objections=result.objections,
        next_best_action=result.next_best_action,
        tokens_in=usage.tokens_in if usage else None,
        tokens_out=usage.tokens_out if usage else None,
        cost_inr=usage.cost_inr if usage else None,
    )
    session.add(row)
    _update_handover_note(conversation, result)
    session.flush()
    audit(
        session,
        "conversation",
        conversation.id,
        "analyse",
        actor,
        after={
            "analysis_id": row.id,
            "trigger": trigger,
            "method": result.method,
            "sentiment": result.sentiment,
            "next_best_action": result.next_best_action,
            "answers_saved": [a["data_point"] for a in saved],
        },
    )
    if rescore:
        scoring_service.score_quietly(session, lead.id, trigger=ScoreTrigger.MESSAGE, actor=actor)
    return row


def _save_answers(session, lead, ids, answers) -> list[dict]:
    saved = []
    for found, message_id in answers:
        point_id = ids.point_ids.get(found.code)
        if point_id is None:
            continue
        session.execute(
            update(QualificationAnswer)
            .where(
                QualificationAnswer.lead_id == lead.id,
                QualificationAnswer.data_point_id == point_id,
                QualificationAnswer.is_current.is_(True),
            )
            .values(is_current=False)
        )
        session.add(
            QualificationAnswer(
                lead_id=lead.id,
                data_point_id=point_id,
                answer_option_id=ids.option_ids.get((found.code, found.option_code or "")),
                value_text=found.text,
                value_number=None if found.number is None else Decimal(str(found.number)),
                confidence=Decimal(str(round(found.confidence, 3))),
                source=AnswerSource.CONVERSATION,
                source_message_id=message_id,
                is_current=True,
            )
        )
        session.flush()
        saved.append({**found.as_dict(), "message_id": message_id})
    return saved


def _update_handover_note(conversation: Conversation, result: L.AnalysisResult) -> None:
    state = dict(conversation.agent_state or {})
    handover = state.get("handover")
    if not handover or not isinstance(handover.get("note"), dict):
        return
    note = dict(handover["note"])
    note["summary"] = result.summary
    note["sentiment"] = result.sentiment
    note["next_best_action"] = result.next_best_action
    note["next_best_action_label"] = result.next_best_action_label
    note["key_facts"] = result.key_facts
    state["handover"] = {**handover, "note": note}
    conversation.agent_state = state


def latest(session: Session, conversation_id: int) -> AiAnalysis | None:
    return session.scalar(
        select(AiAnalysis)
        .where(
            AiAnalysis.conversation_id == conversation_id,
            AiAnalysis.extracted["source"].astext == SOURCE,
        )
        .order_by(AiAnalysis.id.desc())
        .limit(1)
    )


def count(session: Session, conversation_id: int) -> int:
    return len(
        session.scalars(
            select(AiAnalysis.id).where(
                AiAnalysis.conversation_id == conversation_id,
                AiAnalysis.extracted["source"].astext == SOURCE,
            )
        ).all()
    )
