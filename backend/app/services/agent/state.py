"""What the agent remembers between messages, saved in lq.conversation.agent_state (JSON).

Unknown keys are ignored and missing keys get defaults, so a state saved by an older version
still loads.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

STATE_VERSION = 1

# Stages
OPENING = "opening"  # opening message sent, waiting for the first reply
ASKING = "asking"  # asking questions
CONFIRM_STOP = "confirm_stop"  # the AI thinks the student wants to stop: we ask to be sure
OFFER = "offer"  # offered another programme (re-route), waiting for yes / no
PAUSED = "paused"  # "not right now": the next message resumes the conversation
HANDOVER = "handover"  # the student asked for a person; the agent stops asking questions
DONE = "done"  # every question asked; a counsellor takes it from here
CLOSED = "closed"  # stop, wrong number, not interested, not eligible

STAGES = (OPENING, ASKING, CONFIRM_STOP, OFFER, PAUSED, HANDOVER, DONE, CLOSED)
MAX_NOTES = 10


@dataclass
class AgentState:
    version: int = STATE_VERSION
    stage: str = OPENING
    language: str = "en"
    current: str | None = None  # data point code being asked
    mode: str = "ask"  # ask | confirm (confirm a CRM-note answer)
    asked: dict[str, int] = field(default_factory=dict)  # times each question was asked
    skipped: list[str] = field(default_factory=list)  # asked too often without an answer
    offer: dict[str, Any] | None = None  # {"programme_code", "programme_name", "asked"}
    declined: list[str] = field(default_factory=list)  # programmes the student said no to
    turns: int = 0  # student messages
    eligibility: dict[str, Any] | None = None  # last eligibility view (see flow.EligView)
    qualified: bool = False
    handover: dict[str, Any] | None = None  # {"reason", "turn"}
    closed_reason: str | None = None
    notes: list[str] = field(default_factory=list)  # student questions for the counsellor
    objections: list[str] = field(default_factory=list)  # objection types already answered
    misses: list[str] = field(default_factory=list)  # questions the knowledge base couldn't answer
    answered: int = 0  # questions answered from the knowledge base
    translations: dict[str, str] = field(default_factory=dict)  # "code:lang" -> question text
    human: dict[str, Any] | None = None
    seen_message_id: int = 0
    waiting_replied_on: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AgentState:
        data = data or {}
        known = {f.name for f in fields(cls)}
        state = cls(**{k: v for k, v in data.items() if k in known})
        if state.stage not in STAGES:
            state.stage = ASKING
        state.asked = {str(k): int(v) for k, v in (state.asked or {}).items()}
        state.skipped = list(state.skipped or [])
        state.declined = list(state.declined or [])
        state.notes = list(state.notes or [])
        state.objections = list(state.objections or [])
        state.misses = list(state.misses or [])
        state.translations = dict(state.translations or {})
        state.seen_message_id = int(state.seen_message_id or 0)
        return state

    def add_note(self, text: str) -> None:
        text = " ".join(text.split())[:300]
        if text and text not in self.notes and len(self.notes) < MAX_NOTES:
            self.notes.append(text)

    def add_miss(self, text: str) -> None:
        text = " ".join(text.split())[:300]
        if text and len(self.misses) < MAX_NOTES:
            self.misses.append(text)

    @property
    def is_closed(self) -> bool:
        return self.stage == CLOSED
