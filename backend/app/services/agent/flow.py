"""One student message in, the agent's reply out: the conversation step graph (Step 17a).

    student message
      -> 1. stop / wrong number / not interested (word lists, always first)
      -> 2. stage: opening, asking, offer (re-route), confirm stop, paused, handover, done
      -> 3. understand: rules first, at most one AI call
      -> 4. save answers (source = conversation)
      -> 5. eligibility check after eligibility answers: continue, offer another programme,
            or close kindly
      -> 6. next question (planner), or wrap up
      -> 7. reply: configured question text + fixed phrases

Plain Python, no framework: each step is a method, the state lives in AgentState (saved in
lq.conversation.agent_state). Database work goes through `Ports`, so the whole flow can be
tested without PostgreSQL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from app.services.agent import answers as A
from app.services.agent import objections as O
from app.services.agent import planner, replies, signals
from app.services.agent import state as S
from app.services.agent.handover import build_note
from app.services.agent.planner import CONFIRM, EligView
from app.services.agent.replies import Reply, join, phrase
from app.services.agent.setup import (
    DIM_ELIGIBILITY,
    DP_CONTACT_TIME,
    DP_NEXT_STEP,
    FALLBACK_OPTIONS,
    NEXT_STEP_CALLBACK,
    Found,
    Known,
    Setup,
)
from app.services.agent.state import AgentState
from app.services.agent.understand import (
    Understanding,
    detect_language,
    needs_ai,
    opening_reply,
    understand_rules,
    words_of,
    yes_no,
)

# Actions for conversation_service to carry out on the lead and the conversation
ENGAGED = "engaged"
NURTURE = "nurture"
QUALIFIED = "qualified"
OPT_OUT = "opt_out"
WRONG_NUMBER = "wrong_number"
NOT_INTERESTED = "not_interested"
CLOSE = "close_conversation"
HANDOVER = "handover"
REROUTED = "rerouted"
OBJECTION = "objection"
DP_FEE = "fee_fit"
CANNOT_AFFORD = "cannot_afford"

TIME_WORDS = re.compile(
    r"\b(morning|afternoon|evening|night|weekend|weekends|saturday|sunday|monday|tuesday|"
    r"wednesday|thursday|friday|tomorrow|today|subah|shaam|sham|raat|dopahar|baje|am|pm|"
    r"\d{1,2}\s*(?:am|pm|baje)|after\s+\d|before\s+\d|anytime|any time)\b"
)
FAILED_ELIGIBILITY = ("not_eligible",)
GOOD_ELIGIBILITY = ("eligible", "needs_review")


@dataclass
class Incoming:
    text: str
    quick_reply: str | None = None  # the button text, when the student tapped one


@dataclass
class Action:
    kind: str
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, **self.data}


@dataclass
class TurnResult:
    replies: list[Reply] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


class Ports(Protocol):
    """What the flow needs from the database (conversation_service) or a test."""

    def save_answers(self, answers: list[Found]) -> None: ...

    def discard_answer(self, code: str) -> None:
        """The student said a CRM-note answer is wrong: it is no longer current."""

    def eligibility(self) -> EligView: ...

    def switch_programme(self, code: str) -> tuple[Setup, dict[str, Known]]: ...

    def understand_ai(
        self, text: str, setup: Setup, current: str | None, open_codes: list[str], language: str
    ) -> Understanding | None:
        """Understanding(ai='used'), Understanding(ai='off') when AI is not set up,
        or None when the call failed."""

    def kb_answer(
        self,
        message: str,
        *,
        setup: Setup,
        language: str,
        objection: str | None = None,
        query: str | None = None,
    ) -> A.KbAnswer:
        """Search the knowledge base (query, else the message) and let the AI answer from the
        passages; the answer is already checked (answers.check). Step 17b."""

    def translate(self, text: str, language: str) -> tuple[str | None, int]:
        """(translated question or None, AI calls made). Step 17b."""


def opening(
    state: AgentState, setup: Setup, *, name: str | None, brand: str, programme: str | None
) -> TurnResult:
    state.stage = S.OPENING
    reply = replies.opening(state.language, name=name, brand=brand, programme=programme)
    return TurnResult([reply], [], {"stage": state.stage, "language": state.language})


class Turn:
    """Handles one student message. Create one per message."""

    def __init__(
        self,
        state: AgentState,
        setup: Setup,
        known: dict[str, Known],
        ports: Ports,
        *,
        today: date,
        max_turns: int = 40,
        max_attempts: int = 2,
        name: str | None = None,
        max_ai_calls: int = 2,
        kb_answers: bool = True,
    ) -> None:
        self.state = state
        self.setup = setup
        self.known = dict(known)
        self.ports = ports
        self.today = today
        self.max_turns = max_turns
        self.max_attempts = max_attempts
        self.name = name
        self.parts: list[str] = []  # what the agent says before the question
        self.result = TurnResult()
        self.saved: list[Found] = []
        self.understood: Understanding | None = None
        self.noted = False  # the student asked something or raised a concern
        self.max_ai_calls = max_ai_calls
        self.kb_answers = kb_answers
        self.ai_calls = 0
        self.sources: list[dict] = []  # knowledge-base passages used in this reply
        self.welcome = False

    # -----------------------------------------------------------------------------------
    @property
    def lang(self) -> str:
        return self.state.language

    def say(self, key: str, **values: object) -> None:
        self.parts.append(phrase(key, self.lang, **values))

    def act(self, action: str, /, **data: Any) -> None:
        self.result.actions.append(Action(action, data))

    def reply(self, text: str, quick_replies: list[str] | None = None) -> TurnResult:
        message = join(*self.parts, text)
        if message:
            self.result.replies.append(
                Reply(message, list(quick_replies or []), sources=list(self.sources))
            )
        return self.finish()

    def finish(self) -> TurnResult:
        if self.parts and not self.result.replies:
            self.result.replies.append(Reply(join(*self.parts), sources=list(self.sources)))
        state = self.state
        self.result.detail.update(
            {
                "stage": state.stage,
                "language": state.language,
                "asking": state.current,
                "answers": [f.as_dict() for f in self.saved],
                "ai": self.understood.ai if self.understood else "not_needed",
                "intent": self.understood.intent if self.understood else None,
                "eligibility": (state.eligibility or {}).get("outcome"),
                "qualified": state.qualified,
                "ai_calls": self.ai_calls,
            }
        )
        return self.result

    # -----------------------------------------------------------------------------------
    def run(self, message: Incoming) -> TurnResult:
        state = self.state
        text = (message.quick_reply or message.text or "").strip()
        state.turns += 1
        language = detect_language(text)
        if language:
            state.language = language
        signal = signals.detect(text)
        self.result.detail["signal"] = signal.kind if signal else None

        if signal and signal.kind in (signals.STOP, signals.WRONG_NUMBER, signals.NOT_INTERESTED):
            return self.close_by_signal(signal)
        if state.stage == S.CLOSED:
            return self.finish()  # closed: nothing more to say
        if state.human:
            return TurnResult(detail={"counsellor_mode": True})
        if state.stage == S.CONFIRM_STOP:
            answer = yes_no(text)
            if answer is True:
                return self.close_by_signal(signals.Signal(signals.STOP, "opted_out", "confirmed"))
            state.stage = S.ASKING
            if answer is False:
                self.say("stay")
                return self.next_question()
        if state.turns > self.max_turns and state.stage not in (S.HANDOVER, S.DONE):
            return self.handover("turn_limit", text)
        if signal and signal.kind == signals.HUMAN and state.stage != S.HANDOVER:
            return self.handover("asked_for_person", text)
        if state.stage in (S.HANDOVER, S.DONE):
            return self.waiting(text)
        if state.stage == S.PAUSED:
            state.stage = S.ASKING
            self.act(ENGAGED)
            self.say("welcome_back")
            self.welcome = True
        if state.stage == S.OPENING:
            if opening_reply(text) == "not_now":
                state.stage = S.PAUSED
                self.act(NURTURE)
                return self.reply(phrase("not_now", self.lang))
            state.stage = S.ASKING
            self.act(ENGAGED)
            return self.answer(text, opening=True)
        if state.stage == S.OFFER:
            return self.offer_reply(text)
        return self.answer(text)

    # -----------------------------------------------------------------------------------
    # Closing and handing over
    # -----------------------------------------------------------------------------------
    def close_by_signal(self, signal: signals.Signal) -> TurnResult:
        state = self.state
        if state.stage == S.CLOSED and state.closed_reason == signal.reason:
            return self.finish()  # already done: no second confirmation
        if state.closed_reason == "opted_out":
            return self.finish()  # opted out: we never message again
        state.stage = S.CLOSED
        state.closed_reason = signal.reason
        state.current = None
        if signal.kind == signals.STOP:
            self.act(OPT_OUT, phrase=signal.phrase)
            return self.reply(phrase("stop", self.lang))
        if signal.kind == signals.WRONG_NUMBER:
            self.act(WRONG_NUMBER, phrase=signal.phrase)
            return self.reply(phrase("wrong_number", self.lang))
        self.act(NOT_INTERESTED, reason=signal.reason, phrase=signal.phrase)
        key = "enrolled_elsewhere" if signal.reason == "enrolled_elsewhere" else "not_interested"
        return self.reply(phrase(key, self.lang))

    def close(self, reason: str, reply: Reply) -> TurnResult:
        self.state.stage = S.CLOSED
        self.state.closed_reason = reason
        self.state.current = None
        self.act(CLOSE, reason=reason)
        return self.reply(reply.text, reply.quick_replies)

    def handover(self, reason: str, text: str) -> TurnResult:
        state = self.state
        state.stage = S.HANDOVER
        if state.handover is None:
            state.handover = {"reason": reason, "turn": state.turns}
            self.act(HANDOVER, reason=reason)
        if reason == "asked_for_person":
            point = self.setup.points.get(DP_NEXT_STEP)
            answer = self.known.get(DP_NEXT_STEP)
            if (
                point
                and point.option(NEXT_STEP_CALLBACK)
                and (answer is None or answer.option_code != NEXT_STEP_CALLBACK)
            ):
                self.save(
                    [
                        Found(
                            DP_NEXT_STEP,
                            option_code=NEXT_STEP_CALLBACK,
                            text=text[:200],
                            confidence=0.9,
                        )
                    ]
                )
            self.save(self.contact_time_in(text))
        self.say("turn_limit" if reason == "turn_limit" else "handover")
        self.check_qualified()
        self.refresh_note()
        for action in self.result.actions:
            if action.kind == HANDOVER:
                action.data["note"] = state.handover.get("note")
        return self.ask_contact_time() or self.finish()

    def refresh_note(self) -> None:
        state = self.state
        if state.handover is not None:
            state.handover["note"] = build_note(
                state, self.setup, self.known, state.handover.get("reason", "")
            )

    def contact_time_in(self, text: str) -> list[Found]:
        point = self.setup.points.get(DP_CONTACT_TIME)
        if point is None or not TIME_WORDS.search(" ".join(words_of(text))):
            return []
        return [Found(DP_CONTACT_TIME, text=" ".join(text.split())[:200], confidence=0.85)]

    def ask_contact_time(self) -> TurnResult | None:
        point = self.setup.points.get(DP_CONTACT_TIME)
        state = self.state
        if (
            point is None
            or not point.askable
            or DP_CONTACT_TIME in self.known
            or DP_CONTACT_TIME in state.skipped
        ):
            state.current = None
            return None
        state.current, state.mode = DP_CONTACT_TIME, planner.ASK
        state.asked[DP_CONTACT_TIME] = state.asked.get(DP_CONTACT_TIME, 0) + 1
        text, quick = self.question_text(point)
        return self.reply(text, quick)

    def waiting(self, text: str) -> TurnResult:
        """After a handover or when every question was asked: take answers, say a counsellor
        will be in touch. No AI."""
        state = self.state
        current = state.current if state.current == DP_CONTACT_TIME else None
        understood = understand_rules(text, self.setup, self.today, current=current)
        self.understood = understood
        if (
            current
            and not understood.answer_for(current)
            and TIME_WORDS.search(" ".join(words_of(text)))
        ):
            understood.answers.append(Found(current, text=" ".join(text.split())[:200]))
        self.save(understood.answers)
        if understood.intent == "question" and understood.question:
            self.handle_question(understood.question, escalate=False)
        self.check_qualified()
        self.refresh_note()
        if current and DP_CONTACT_TIME not in self.known:
            if state.asked.get(current, 0) < self.max_attempts:
                self.say("not_understood")
                return self.ask_contact_time() or self.finish()
            state.skipped.append(current)
        state.current = None
        key = "handover_waiting" if state.stage == S.HANDOVER else "done_waiting"
        return self.reply(phrase(key, self.lang))

    # -----------------------------------------------------------------------------------
    # Re-route offer
    # -----------------------------------------------------------------------------------
    def offer_reply(self, text: str) -> TurnResult:
        state = self.state
        offer = state.offer or {}
        code, name = offer.get("programme_code"), offer.get("programme_name") or ""
        answer = yes_no(text)
        if answer is None and opening_reply(text) == "interested":
            answer = True
        if answer is True and code:
            self.setup, self.known = self.ports.switch_programme(code)
            self.act(REROUTED, programme_code=code)
            state.offer = None
            state.stage = S.ASKING
            state.eligibility = None
            self.say("reroute_accepted", programme=name)
            outcome = self.run_eligibility()
            if outcome is not None:
                return outcome
            return self.next_question()
        if answer is False:
            if code:
                state.declined.append(code)
            state.offer = None
            return self.close("declined_offer", Reply(phrase("reroute_declined", self.lang)))
        offer["asked"] = int(offer.get("asked", 1)) + 1
        state.offer = offer
        if offer["asked"] > self.max_attempts:
            state.offer = None
            return self.handover("unclear_offer", text)
        self.say("not_understood")
        return self.reply(
            phrase("offer_again", self.lang, programme=name), replies.yes_no_replies(self.lang)
        )

    # -----------------------------------------------------------------------------------
    # Answers
    # -----------------------------------------------------------------------------------
    def save(self, found: list[Found]) -> list[Found]:
        new = []
        for item in found:
            if item.code not in self.setup.points:
                continue
            old = self.known.get(item.code)
            if (
                old is not None
                and old.confirmed
                and item.how != "confirmed"
                and old.option_code == item.option_code
                and _same_number(old.number, item.number)
                and (item.option_code or item.number is not None or old.text == item.text)
            ):
                continue  # nothing new
            if any(n.code == item.code for n in new):
                continue
            new.append(item)
        if new:
            self.ports.save_answers(new)
            for item in new:
                self.known[item.code] = item.as_known()
            self.saved.extend(new)
        return new

    def answer(self, text: str, *, opening: bool = False) -> TurnResult:
        state = self.state
        current = None if opening else state.current
        point = self.setup.points.get(current) if current else None
        if point is None:
            current = None  # e.g. the question was switched off since it was asked
        if point is not None and state.mode == CONFIRM and current in self.known:
            direct = understand_rules(text, self.setup, self.today, current=current)
            answer = None if direct.answer_for(current) else yes_no(text)
            if answer is True:
                old = self.known[current]
                self.save(
                    [
                        Found(
                            current,
                            old.option_code,
                            _float(old.number),
                            old.text,
                            confidence=0.9,
                            how="confirmed",
                        )
                    ]
                )
                return self.after_answers(text, current, answered=True)
            if answer is False:
                self.ports.discard_answer(current)
                self.known.pop(current, None)
                state.mode = planner.ASK
                self.say("corrected")
                return self.next_question()
            # anything else: read it as the answer itself

        understood = understand_rules(text, self.setup, self.today, current=current)
        self.understood = understood
        if needs_ai(text, understood, current):
            self.ask_ai(text, understood, current)
        if understood.language and not detect_language(text):
            state.language = understood.language
        if understood.intent == "stop":
            state.stage = S.CONFIRM_STOP
            return self.reply(
                phrase("confirm_stop", self.lang),
                [phrase("yes_stop", self.lang), phrase("no_continue", self.lang)],
            )
        if understood.intent == "wants_person":
            return self.handover("asked_for_person", text)
        objection = O.detect(text, current=current)
        if objection is None and understood.intent == "objection":
            objection = O.from_ai(understood.objection)
        if objection is not None:
            outcome = self.handle_objection(objection, text, understood)
            if outcome is not None:
                return outcome
        elif understood.intent in ("question", "objection"):
            outcome = self.handle_question(understood.question or text)
            if outcome is not None:
                return outcome
        self.save(understood.answers)
        answered = bool(current and understood.answer_for(current))
        return self.after_answers(text, current, answered=answered, opening=opening)

    def ask_ai(self, text: str, understood: Understanding, current: str | None) -> None:
        open_codes = [
            p.code
            for p in self.setup.ordered()
            if p.code == current or p.code not in self.known or not self.known[p.code].confirmed
        ][:12]
        if self.ai_calls >= self.max_ai_calls:
            understood.ai = "skipped"
            return
        ai = self.ports.understand_ai(text, self.setup, current, open_codes, self.lang)
        if ai is None or ai.ai == "used":
            self.ai_calls += 1
        if ai is None:
            understood.ai = "failed"
            return
        if ai.ai != "used":
            understood.ai = ai.ai
            return
        understood.ai = "used"
        for item in ai.answers:
            mine = understood.answer_for(item.code)
            if mine is None:
                understood.answers.append(item)
            elif understood.conflict and item.code == current:
                understood.answers[understood.answers.index(mine)] = item
        if ai.intent in ("stop", "wants_person", "question", "objection"):
            understood.intent = ai.intent
            understood.question = ai.question or understood.question
            understood.objection = ai.objection
        elif understood.answers and understood.intent == "other":
            understood.intent = "answer"
        if ai.language:
            understood.language = ai.language

    def after_answers(
        self, text: str, current: str | None, *, answered: bool, opening: bool = False
    ) -> TurnResult:
        state = self.state
        eligibility_changed = any(
            f.code in self.setup.points and self.setup.points[f.code].dimension == DIM_ELIGIBILITY
            for f in self.saved
        )
        if eligibility_changed or state.eligibility is None:
            outcome = self.run_eligibility()
            if outcome is not None:
                return outcome
        if current and not answered and not self.noted:
            if state.asked.get(current, 0) >= self.max_attempts:
                self.skip(current)
            elif not self.saved:
                self.say("not_understood")
        if self.saved or (opening and not self.noted):
            self.parts.insert(1 if self.welcome else 0, replies.ack(self.lang, state.turns))
        self.check_qualified()
        return self.next_question()

    # -----------------------------------------------------------------------------------
    # Questions and objections (Step 17b)
    # -----------------------------------------------------------------------------------
    def kb(self, message: str, *, objection: str | None = None, query: str | None = None):
        if not self.kb_answers:
            result = A.KbAnswer(A.OFF, reason="knowledge-base answers are switched off")
        elif self.ai_calls >= self.max_ai_calls:
            result = A.KbAnswer(A.SKIPPED, reason="this message already used its AI calls")
        else:
            result = self.ports.kb_answer(
                message, setup=self.setup, language=self.lang, objection=objection, query=query
            )
            self.ai_calls += getattr(result, "calls", 0)
        self.result.detail["knowledge"] = result.as_dict()
        if result.answered:
            self.sources.extend(result.sources)
        return result

    def handle_question(self, question: str, *, escalate: bool = True) -> TurnResult | None:
        """Answer from the knowledge base, or note it for the counsellor. A question that
        could not be answered before, asked again, goes to a counsellor."""
        state = self.state
        self.noted = True
        result = self.kb(question)
        if result.answered:
            state.answered += 1
            self.parts.append(result.text)
            if A.about_fees(result.text):
                self.say("fees_disclaimer")
            return None
        if result.status in A.MISSES:
            repeated = any(A.same_question(question, earlier) for earlier in state.misses)
            state.add_miss(question)
            if repeated and escalate:
                state.add_note(question)
                return self.handover("unanswered_question", question)
        state.add_note(question)
        self.say("question_noted")
        return None

    def handle_objection(
        self, objection: O.Objection, text: str, understood: Understanding
    ) -> TurnResult | None:
        """An empathetic opening + facts from the knowledge base. A fee worry is not 'cannot
        afford' until the EMI and loan options were shared (or 'even with EMI')."""
        state = self.state
        self.noted = True
        kind = objection.kind
        repeated = kind in state.objections
        if kind == O.FEES:
            if objection.even_with_emi or repeated:
                understood.answers = [a for a in understood.answers if a.code != DP_FEE]
                point = self.setup.points.get(DP_FEE)
                if point is not None and point.option(CANNOT_AFFORD):
                    understood.answers.append(
                        Found(DP_FEE, option_code=CANNOT_AFFORD, text=text[:200], confidence=0.9)
                    )
                self.record_objection(objection, repeated=True)
                self.say("fees_noted")
                return None
            understood.answers = [
                a
                for a in understood.answers
                if not (a.code == DP_FEE and a.option_code == CANNOT_AFFORD)
            ]
        elif repeated:
            self.record_objection(objection, repeated=True)
            return self.handover("repeated_objection", text)
        state.objections.append(kind)
        self.record_objection(objection, repeated=False)
        self.parts.append(O.opening(kind, self.lang))
        query = O.search_query(kind, self.setup.programme_name)
        if query is None:
            return None
        result = self.kb(text, objection=kind, query=query)
        if result.answered:
            self.parts.append(result.text)
            if A.about_fees(result.text):
                self.say("fees_disclaimer")
        else:
            self.say("objection_more")
        return None

    def record_objection(self, objection: O.Objection, *, repeated: bool) -> None:
        self.result.detail["objection"] = objection.kind
        self.act(
            OBJECTION,
            kind=objection.kind,
            phrase=objection.phrase,
            detected_by=objection.detected_by,
            repeated=repeated,
        )

    def question_text(self, point) -> tuple[str, list[str]]:
        """The configured text; when there is none in the student's language, a one-time AI
        translation (kept for this conversation). Buttons stay as configured."""
        text, quick = replies.question(point, self.lang)
        language = self.lang
        if language == "en" or language in point.questions or not point.questions:
            return text, quick
        key = f"{point.code}:{language}"
        cached = self.state.translations.get(key)
        if cached:
            return cached, quick
        if not self.kb_answers or self.ai_calls >= self.max_ai_calls:
            return text, quick
        translated, calls = self.ports.translate(text, language)
        self.ai_calls += calls
        if translated:
            self.state.translations[key] = translated
            return translated, quick
        return text, quick

    def skip(self, code: str) -> None:
        point = self.setup.points[code]
        state = self.state
        if code not in state.skipped:
            state.skipped.append(code)
        fallback = next((o for o in FALLBACK_OPTIONS if point.option(o)), None)
        if fallback and code not in self.known:
            self.save([Found(code, option_code=fallback, confidence=0.3, how="skipped")])
        state.current = None

    # -----------------------------------------------------------------------------------
    # Eligibility
    # -----------------------------------------------------------------------------------
    def run_eligibility(self) -> TurnResult | None:
        """Check eligibility; returns a finished turn when the conversation goes another way
        (offer another programme, or close), else None."""
        state = self.state
        view = self.ports.eligibility()
        state.eligibility = view.to_dict()
        offer_code = view.route_to if view.route_to not in state.declined else None
        reroute = view.outcome == "rerouted" or (
            view.outcome == "eligible" and not view.programme_code and view.route_to
        )
        if reroute and offer_code:
            state.stage = S.OFFER
            state.offer = {
                "programme_code": offer_code,
                "programme_name": view.route_name or offer_code,
                "asked": 1,
            }
            state.current = None
            reply = replies.offer(
                self.lang,
                programme=view.route_name or offer_code,
                enquired=self.setup.programme_name if view.programme_code else None,
                summary=view.summary,
            )
            return self.reply(reply.text, reply.quick_replies)
        if view.outcome in FAILED_ELIGIBILITY or (view.outcome == "rerouted" and not offer_code):
            enquired = self.setup.programme_name if view.programme_code else None
            return self.close(
                "not_eligible",
                replies.not_eligible(self.lang, enquired=enquired, summary=view.summary),
            )
        return None

    def check_qualified(self) -> None:
        state = self.state
        if state.qualified:
            return
        view = EligView.from_dict(state.eligibility)
        if view is None or view.outcome not in GOOD_ELIGIBILITY:
            return
        if planner.required_open(self.setup, self.known):
            return
        state.qualified = True
        self.act(QUALIFIED)

    # -----------------------------------------------------------------------------------
    # Next question / wrap up
    # -----------------------------------------------------------------------------------
    def next_question(self) -> TurnResult:
        state = self.state
        step = planner.plan(self.setup, self.known, state)
        if step is not None:
            point = self.setup.points[step.code]
            again = step.code == state.current
            state.current, state.mode = step.code, step.mode
            if not (again and self.noted):  # a question or concern is not a failed attempt
                state.asked[step.code] = state.asked.get(step.code, 0) + 1
            if step.mode == CONFIRM:
                reply = replies.confirm(point, self.known[step.code], self.lang)
                return self.reply(reply.text, reply.quick_replies)
            text, quick = self.question_text(point)
            return self.reply(text, quick)
        state.current = None
        self.check_qualified()
        next_step = self.known.get(DP_NEXT_STEP)
        if next_step and next_step.option_code == NEXT_STEP_CALLBACK and state.handover is None:
            state.handover = {"reason": "callback_requested", "turn": state.turns}
            self.refresh_note()
            self.act(HANDOVER, reason="callback_requested", note=state.handover["note"])
        state.stage = S.DONE
        name_part = f", {self.name}" if self.name else ""
        key = "done_details" if next_step and next_step.option_code == "fees_or_details" else "done"
        return self.reply(phrase(key, self.lang, name_part=name_part))


def _float(value) -> float | None:
    return None if value is None else float(value)


def _same_number(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 1e-9
