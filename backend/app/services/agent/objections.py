"""Objections (Step 17b): spotted by word lists first, the AI's reading as backup.

Seven types, each with a fixed, empathetic opening in English and Hinglish, and (for most) a
knowledge-base search that finds the facts to share:

    fees          "too expensive", "bahut mehenga"          -> EMI and loan options
    time          "no time", "busy with job"                -> schedule, duration, flexibility
    recognition   "is it UGC approved?", "valid degree?"    -> approvals, recognition
    online_value  "is an online degree worth it?"           -> value, equivalence
    placement     "will I get a job?", "placement?"         -> career support
    family        "need to ask my father"                   -> (no facts, just the opening)
    thinking      "let me think", "sochna padega"           -> (no facts, just the opening)

A fee objection is not the answer "cannot afford": the agent first shares the EMI and loan
options. Only "can't afford even with EMI" (or the fee worry again after the options were
shared) records cannot_afford.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.agent.signals import normalise

FEES = "fees"
TIME = "time"
RECOGNITION = "recognition"
ONLINE_VALUE = "online_value"
PLACEMENT = "placement"
FAMILY = "family"
THINKING = "thinking"
KINDS = (FEES, TIME, RECOGNITION, ONLINE_VALUE, PLACEMENT, FAMILY, THINKING)

PHRASES: dict[str, tuple[str, ...]] = {
    FEES: (
        "too expensive", "expensive", "costly", "can't afford", "cant afford", "cannot afford",
        "not affordable", "bahut mehenga", "mehenga", "mehnga", "mahenga", "fees zyada",
        "fee zyada", "fees jyada", "fee jyada", "zyada fees", "out of budget", "budget nahi",
        "fees are high", "fee is high", "high fees", "fees is high", "afford nahi",
        "paise nahi", "itne paise",
    ),
    TIME: (
        "no time", "don't have time", "dont have time", "do not have time", "busy with job",
        "busy with work", "busy with my job", "time nahi", "samay nahi", "too busy",
        "can't manage time", "cant manage time", "hard to manage", "manage with job",
        "manage with my job", "working full time", "time kaise manage",
    ),
    RECOGNITION: (
        "ugc", "aicte", "naac", "approved", "recognised", "recognized",
        "recognition", "valid degree", "degree valid", "is it valid", "validity",
        "accredited", "accreditation", "fake degree", "genuine",
    ),
    ONLINE_VALUE: (
        "online degree worth", "worth it", "value of online", "online ki value",
        "online degree value", "regular vs online", "online vs regular",
        "companies accept online", "do companies accept", "is online mba good",
        "online mba worth", "online degree accepted",
    ),
    PLACEMENT: (
        "placement", "placements", "job guarantee", "will i get a job", "get a job after",
        "job milegi", "naukri milegi", "job lagegi", "salary after", "placement support",
        "job assistance",
    ),
    FAMILY: (
        "need to ask my", "have to ask my", "will ask my", "ask my father", "ask my parents",
        "ask my family", "ask my husband", "ask my wife", "papa se puchna", "papa se poochna",
        "ghar pe puchna", "ghar par puchna", "ghar walon se puchna", "family se puchna",
        "puchna padega", "poochna padega",
    ),
    THINKING: (
        "let me think", "will think", "think about it", "need to think", "sochna padega",
        "soch ke batata", "soch ke bataunga", "soch kar batata", "soch kar bataunga",
        "will let you know", "i'll get back", "will get back", "need time to decide",
        "not decided yet",
    ),
}  # fmt: skip
EVEN_WITH_EMI = (
    "even with emi", "even with an emi", "even emi", "emi bhi nahi", "emi bhi mushkil",
    "even with a loan", "even with loan", "loan bhi nahi", "even in emi", "emi also",
    "not even emi", "emi is also",
)  # fmt: skip
NEG_BEFORE = {"not", "isn't", "isnt", "never", "no", "without"}
NEG_AFTER = {"nahi", "nahin"}
SOFTENERS = {"too", "that", "very", "so", "really", "at"}
SEARCH_QUERY = {
    FEES: "{programme} fees EMI instalment loan payment options",
    TIME: "{programme} study hours schedule flexible weekend classes duration",
    RECOGNITION: "{programme} UGC approval recognition accreditation valid degree",
    ONLINE_VALUE: "online degree value recognition employers equivalent regular",
    PLACEMENT: "{programme} placement career support jobs",
}

OPENINGS: dict[str, dict[str, str]] = {
    "en": {
        FEES: "I understand, fees are a big decision.",
        TIME: "I understand, studying alongside work is a real concern.",
        RECOGNITION: "That's an important question.",
        ONLINE_VALUE: "Good question, many students ask this.",
        PLACEMENT: "I understand, a good career outcome matters.",
        FAMILY: "Of course, it's good to involve your family.",
        THINKING: "Of course, take your time.",
    },
    "hi": {
        FEES: "Samajh sakta hoon, fees ek bada decision hai.",
        TIME: "Samajh sakta hoon, job ke saath padhai manage karna sahi chinta hai.",
        RECOGNITION: "Yeh bahut zaroori sawaal hai.",
        ONLINE_VALUE: "Accha sawaal hai, kaafi students yeh poochte hain.",
        PLACEMENT: "Samajh sakta hoon, accha career outcome zaroori hai.",
        FAMILY: "Bilkul, family se baat karna accha hai.",
        THINKING: "Bilkul, aap aaram se sochiye.",
    },
}


@dataclass(frozen=True)
class Objection:
    kind: str
    phrase: str
    detected_by: str = "rules"  # rules | ai
    even_with_emi: bool = False  # "can't afford even with EMI"


def _spans(words: list[str], phrase: str) -> list[tuple[int, int]]:
    target = phrase.split()
    size = len(target)
    return [(i, i + size) for i in range(len(words) - size + 1) if words[i : i + size] == target]


def _negated(words: list[str], start: int, end: int) -> bool:
    if start >= 1 and words[start - 1] in NEG_BEFORE:
        return True  # "not expensive"
    if start >= 2 and words[start - 1] in SOFTENERS and words[start - 2] in NEG_BEFORE:
        return True  # "not that expensive", "isn't very costly"
    return end < len(words) and words[end] in NEG_AFTER  # "mehenga nahi"


def has_any(text: str | None, phrases) -> bool:
    words = normalise(text).split()
    return any(_spans(words, p) for p in phrases)


def detect(text: str | None, *, current: str | None = None) -> Objection | None:
    """The first objection type found in the message (fees first), or None."""
    words = normalise(text).split()
    if not words:
        return None
    for kind in KINDS:
        if kind == FAMILY and current == "decision_maker":
            continue  # "I'll ask my parents" answers "who decides"
        for phrase in PHRASES[kind]:
            for start, end in _spans(words, phrase):
                if _negated(words, start, end):
                    continue
                return Objection(kind, phrase, even_with_emi=kind == FEES and _even(words))
    if _even(words):
        return Objection(FEES, "even with emi", even_with_emi=True)
    return None


def _even(words: list[str]) -> bool:
    return any(_spans(words, p) for p in EVEN_WITH_EMI)


def from_ai(kind: str | None) -> Objection | None:
    kind = (kind or "").strip().lower()
    return Objection(kind, "", detected_by="ai") if kind in KINDS else None


def opening(kind: str, language: str) -> str:
    table = OPENINGS.get(language) or OPENINGS["en"]
    return table.get(kind) or OPENINGS["en"][kind]


def search_query(kind: str, programme: str | None) -> str | None:
    template = SEARCH_QUERY.get(kind)
    if template is None:
        return None
    return " ".join(template.format(programme=programme or "").split())
