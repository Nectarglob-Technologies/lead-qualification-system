"""Test helpers for the conversation agent (no database).

- seed_setup(): the questions setup read from sql/02_lead_qualification_seed.sql, so the
  tests use exactly the data points, options and question texts of the real seed.
- FakePorts: answers kept in memory; eligibility from the real (pure) Step 16 engine.
- ScriptedAI: plays the AI's part with prepared answers, or fails like an outage.
- Chat: drives a conversation message by message, like conversation_service does.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.services import eligibility as E
from app.services.agent import answers as A
from app.services.agent import flow
from app.services.agent import understand as U
from app.services.agent.planner import EligView
from app.services.agent.setup import (
    UNCONFIRMED_SOURCES,
    Found,
    Known,
    OptionInfo,
    PointInfo,
    QuestionText,
    Setup,
)
from app.services.agent.state import AgentState

SEED = Path(__file__).resolve().parents[3] / "sql" / "02_lead_qualification_seed.sql"
TODAY = date(2026, 11, 23)
_TOKEN = re.compile(r"'((?:[^']|'')*)'|(NULL|true|false)|(-?\d+(?:\.\d+)?)", re.I)


def _row(line: str) -> list:
    values = []
    for text, word, number in _TOKEN.findall(line):
        if word:
            values.append({"null": None, "true": True, "false": False}[word.lower()])
        elif number:
            values.append(float(number) if "." in number else int(number))
        else:
            values.append(text.replace("''", "'"))
    return values


def _section(sql: str, start: str, end: str) -> list[list]:
    block = sql.split(start, 1)[1].split(end, 1)[0]
    rows = [_row(line) for line in block.splitlines() if line.strip().startswith("(")]
    return [row for row in rows if len(row) >= 3]


def _seed_parts():
    sql = SEED.read_text(encoding="utf-8")
    points = _section(sql, "INSERT INTO lq.data_point", ");\n")
    options = _section(sql, "INSERT INTO lq.answer_option", ") AS v(")
    questions = _section(sql, "INSERT INTO lq.question", ") AS v(")
    return points, options, questions


def seed_setup(
    programme_code: str | None = "TST-MBA",
    programme_name: str | None = "Online MBA",
    *,
    excluded: tuple[str, ...] = (),
    required: dict[str, bool] | None = None,
    extra_points: tuple[PointInfo, ...] = (),
) -> Setup:
    points, options, questions = _seed_parts()
    by_point: dict[str, list[OptionInfo]] = {}
    for dp, code, label, *_ in options:
        by_point.setdefault(dp, []).append(OptionInfo(code, label))
    texts: dict[str, dict[str, QuestionText]] = {}
    for dp, lang, text, quick in questions:
        texts.setdefault(dp, {})[lang] = QuestionText(text, tuple(json.loads(quick)))
    infos = {}
    for code, label, dimension, _param, value_type, _pts, is_required, order, hint in points:
        if code in excluded:
            continue
        infos[code] = PointInfo(
            code=code,
            label=label,
            dimension=dimension,
            value_type=value_type,
            required=(required or {}).get(code, bool(is_required)),
            sort_order=int(order),
            options=tuple(by_point.get(code, [])),
            questions=texts.get(code, {}),
            hint=hint,
        )
    for extra in extra_points:
        infos[extra.code] = extra
    return Setup(
        programme_code=programme_code,
        programme_name=programme_name,
        points=infos,
        course_words=("online mba", "mba", "online bba", "bba", "pg certificate in hrm"),
        specialisations=("marketing", "finance", "hr", "operations"),
    )


# ---------------------------------------------------------------------------------------
# Programmes and eligibility (pure engine)
# ---------------------------------------------------------------------------------------
MBA = (
    E.ProgrammeInfo("TST-MBA", "Online MBA", "Test University", "pg"),
    E.Rule(
        "TST-MBA",
        min_qualification="graduate",
        min_graduation_pct=50,
        other_rules={"final_year_allowed": True},
    ),
)
BBA = (
    E.ProgrammeInfo("TST-BBA", "Online BBA", "Test University", "ug"),
    E.Rule("TST-BBA", min_qualification="12th"),
)
EXEC = (
    E.ProgrammeInfo("TST-EMBA", "Executive MBA", "Test University", "executive"),
    E.Rule("TST-EMBA", min_qualification="graduate", min_work_experience_years=3),
)
_FINAL = re.compile(r"\b(final|last)\s+year\b|\bpursuing\b|\bappearing\b|\bstudying\b", re.I)


def profile_from(known: dict[str, Known]) -> E.Profile:
    """Like eligibility_service.load_profile, from in-memory answers."""
    profile = E.Profile()
    q = known.get(E.DP_QUALIFICATION)
    if q:
        profile.qualification = q.option_code
        profile.final_year = bool(_FINAL.search(q.text or ""))
        if q.source in UNCONFIRMED_SOURCES:
            profile.unconfirmed.add("qualification")
    g = known.get(E.DP_GRADUATION)
    if g and g.number is not None:
        profile.graduation_pct = float(g.number)
        if g.source in UNCONFIRMED_SOURCES:
            profile.unconfirmed.add("graduation_pct")
    w = known.get(E.DP_EXPERIENCE)
    if w and w.number is not None:
        profile.work_experience_years = float(w.number)
        if w.source in UNCONFIRMED_SOURCES:
            profile.unconfirmed.add("work_experience_years")
    return profile


CHECK_TO_POINT = {
    "qualification": E.DP_QUALIFICATION,
    "graduation_pct": E.DP_GRADUATION,
    "work_experience": E.DP_EXPERIENCE,
    "age": E.DP_AGE,
}


def check(known, programme_code, programmes) -> EligView:
    """Like eligibility_service.check_lead + conversation_service.eligibility_view."""
    profile = profile_from(known)
    by_code = {info.code: (info, rule) for info, rule in programmes}
    if programme_code is None:
        decisions = [E.evaluate(profile, rule) for _, rule in programmes]
        alternatives = E.suggest(profile, None, list(programmes))
        statuses = {d.status for d in decisions}
        outcome = (
            "eligible" if E.ELIGIBLE in statuses
            else "needs_review" if E.NEEDS_REVIEW in statuses
            else "incomplete" if E.INCOMPLETE in statuses
            else "not_eligible"
        )  # fmt: skip
        missing = sorted({m for d in decisions for m in d.missing})
        route = alternatives[0][0] if alternatives else None
        return EligView(outcome, missing, [], route.code if route else None,
                        route.name if route else None, "", None)  # fmt: skip
    info, rule = by_code[programme_code]
    decision = E.evaluate(profile, rule)
    alternatives = []
    if decision.status == E.NOT_ELIGIBLE:
        alternatives = E.suggest(profile, info, list(programmes))
    outcome = decision.status
    if outcome == E.NOT_ELIGIBLE and alternatives:
        outcome = "rerouted"
    relevant = [CHECK_TO_POINT[c.rule] for c in decision.checks if c.rule in CHECK_TO_POINT]
    route = alternatives[0][0] if alternatives else None
    return EligView(
        outcome,
        list(decision.missing),
        relevant,
        route.code if route else None,
        route.name if route else None,
        decision.summary(),
        programme_code,
    )


# ---------------------------------------------------------------------------------------
# AI stand-in
# ---------------------------------------------------------------------------------------
class ScriptedAI:
    """script: message text -> AiUnderstanding (or a dict for one). down=True: every call
    fails (None), like an Azure outage. Messages not in the script get an empty answer.
    answers: student message -> AiAnswerOut (or a dict) for knowledge-base answers (17b);
      used_passages count in the order fake_search returns them.
    translations: English question -> translated text."""

    def __init__(
        self,
        script: dict | None = None,
        *,
        down: bool = False,
        off: bool = False,
        answers: dict | None = None,
        translations: dict | None = None,
    ):
        self.script = script or {}
        self.down = down
        self.off = off
        self.answers = answers or {}
        self.translations = translations or {}
        self.calls: list[str] = []
        self.answer_calls: list[str] = []
        self.translate_calls: list[str] = []

    def __call__(self, text, setup, current, open_codes, language):
        self.calls.append(text)
        if self.off:
            return U.Understanding(ai="off")
        if self.down:
            return None
        data = self.script.get(text, U.AiUnderstanding())
        if isinstance(data, dict):
            data = U.AiUnderstanding(**data)
        return U.apply_ai(data, setup, set(open_codes) | ({current} if current else set()))


FEE_SHEET = A.Passage(
    101,
    11,
    "Online MBA fee sheet 2026",
    "Online MBA total fee: Rs 1,60,000 for 24 months. EMI from Rs 6,700 per month. "
    "Education loans through partner banks.",
    "Fees",
)
APPROVALS = A.Passage(
    102,
    12,
    "Programme FAQ",
    "The Online MBA is UGC-entitled and the university is NAAC A+ accredited. "
    "The degree is valid for jobs and higher studies.",
    "Recognition",
)
SAMPLE_KB = (FEE_SHEET, APPROVALS)


def fake_search(query: str, kb: tuple, limit: int = 4) -> list:
    words = A.key_words(query)
    scored = []
    for passage in kb:
        overlap = len(words & A.key_words(passage.content + " " + passage.title))
        if overlap:
            scored.append((overlap, passage))
    scored.sort(key=lambda item: -item[0])
    return [p for _, p in scored[:limit]]


@dataclass
class FakePorts:
    setups: dict[str | None, Setup]
    programme_code: str | None = "TST-MBA"
    programmes: tuple = (MBA, BBA)
    known: dict[str, Known] = field(default_factory=dict)
    ai: ScriptedAI = field(default_factory=lambda: ScriptedAI(off=True))
    saved: list[Found] = field(default_factory=list)
    discarded: list[str] = field(default_factory=list)
    switched: list[str] = field(default_factory=list)
    checks: int = 0
    kb: tuple = SAMPLE_KB

    @property
    def setup(self) -> Setup:
        return self.setups[self.programme_code]

    def save_answers(self, answers):
        for item in answers:
            self.saved.append(item)
            self.known[item.code] = item.as_known()

    def discard_answer(self, code):
        self.discarded.append(code)
        self.known.pop(code, None)

    def eligibility(self):
        self.checks += 1
        return check(self.known, self.programme_code, self.programmes)

    def switch_programme(self, code):
        self.switched.append(code)
        self.programme_code = code
        return self.setup, dict(self.known)

    def understand_ai(self, text, setup, current, open_codes, language):
        return self.ai(text, setup, current, open_codes, language)

    def kb_answer(self, message, *, setup, language, objection=None, query=None):
        """Like conversation_service: search, AI answer, the real checks."""
        ai = self.ai
        if ai.off:
            return A.KbAnswer(A.OFF)
        passages = fake_search(query or message, self.kb)
        if not passages:
            return A.KbAnswer(A.NO_ANSWER, reason="nothing found")
        ai.answer_calls.append(message)
        if ai.down:
            return A.KbAnswer(A.FAILED, reason="unavailable", calls=1)
        data = ai.answers.get(message, A.AiAnswerOut())
        if isinstance(data, dict):
            data = A.AiAnswerOut(**data)
        result = A.check(data, passages)
        result.calls = 1
        return result

    def translate(self, text, language):
        ai = self.ai
        if ai.off:
            return None, 0
        ai.translate_calls.append(text)
        if ai.down:
            return None, 1
        translated = ai.translations.get(text)
        return (A.check_translation(text, A.TranslationOut(text=translated)) if translated
                else None), 1  # fmt: skip


class Chat:
    """A conversation: open(), then say() each student message."""

    def __init__(self, ports: FakePorts, *, name: str | None = "Rahul", language: str = "en",
                 max_turns: int = 40, max_attempts: int = 2):  # fmt: skip
        self.ports = ports
        self.state = AgentState(language=language)
        self.name = name
        self.max_turns = max_turns
        self.max_attempts = max_attempts
        self.transcript: list[tuple[str, str]] = []
        self.actions: list[str] = []
        self.last: flow.TurnResult | None = None

    def open(self) -> str:
        result = flow.opening(
            self.state, self.ports.setup, name=self.name, brand="Yangpoo",
            programme=self.ports.setup.programme_name,
        )  # fmt: skip
        text = result.replies[0].text
        self.transcript.append(("agent", text))
        return text

    def say(self, text: str, *, quick: bool = False) -> str:
        turn = flow.Turn(
            self.state, self.ports.setup, self.ports.known, self.ports, today=TODAY,
            max_turns=self.max_turns, max_attempts=self.max_attempts, name=self.name,
        )  # fmt: skip
        message = flow.Incoming(text, text if quick else None)
        self.last = turn.run(message)
        self.transcript.append(("student", text))
        self.actions.extend(a.kind for a in self.last.actions)
        reply = " | ".join(r.text for r in self.last.replies)
        self.transcript.append(("agent", reply))
        return reply

    @property
    def quick_replies(self) -> list[str]:
        if not self.last or not self.last.replies:
            return []
        return self.last.replies[-1].quick_replies

    def answer(self, code: str) -> Known | None:
        return self.ports.known.get(code)

    def show(self) -> str:
        return "\n".join(f"{who:>7}: {text}" for who, text in self.transcript)


def ports_for(programme="TST-MBA", programmes=(MBA, BBA), *, ai=None, known=None, setups=None):
    setups = setups or {
        "TST-MBA": seed_setup("TST-MBA", "Online MBA"),
        "TST-BBA": seed_setup("TST-BBA", "Online BBA"),
        "TST-EMBA": seed_setup("TST-EMBA", "Executive MBA"),
        None: seed_setup(None, None),
    }
    return FakePorts(
        setups=setups,
        programme_code=programme,
        programmes=programmes,
        known=dict(known or {}),
        ai=ai or ScriptedAI(off=True),
    )
