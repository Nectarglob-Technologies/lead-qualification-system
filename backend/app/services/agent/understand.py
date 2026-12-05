"""Reading a student message: rules first, one AI call only when the rules can't tell.

Rules understand (no AI, no cost, always available):
  - quick replies and known words for each answer option, in English, Hindi and Hinglish
    ("EMI works", "EMI chalega", "installments" -> fee_fit = emi)
  - numbers: "around 64%", "7.8 CGPA", "4 saal", "6 months", "25 years old"
  - qualifications: "B.Com 2019" -> graduate; "B.Com final year" -> 12th (final year)
  - planned start: "January", "next month", "baad mein", worked out from today's date
  - which course: "MBA in marketing" -> programme_and_specialisation (+ specialisation)
  - yes / no, questions, the language (English or Hindi/Hinglish)

Answers to questions not asked yet are taken only when they are unmistakable (a degree with
"completed"/a year/a percentage, "64%", "4 years experience"), so "I want to do an MBA" is never
read as "has an MBA".

The AI is asked (one structured call) only when the current question was not answered by the
rules, or the rules found two different answers. Its answers are checked against the setup:
unknown data points, unknown options and impossible numbers are dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel, Field

from app.services.agent.setup import (
    DIM_ELIGIBILITY,
    DP_COURSE_CLARITY,
    DP_SPECIALISATION,
    Found,
    PointInfo,
    Setup,
)
from app.services.agent.signals import normalise

DP_QUALIFICATION = "highest_qualification"
DP_GRADUATION = "graduation_pct"
DP_EXPERIENCE = "work_experience_years"
DP_AGE = "age"
DP_START = "start_intake"

AI_MIN_CONFIDENCE = 0.6
AI_MAX_CONFIDENCE = 0.85
MAX_TEXT = 200

# ---------------------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------------------
YES = {
    "yes", "y", "yeah", "yea", "yep", "yup", "sure", "ok", "okay", "k", "haan", "han", "ha",
    "haa", "haanji", "ji", "jee", "bilkul", "correct", "right", "true", "theek", "thik",
    "sahi", "absolutely", "definitely", "हाँ", "हां", "जी",
}  # fmt: skip
NO = {
    "no", "n", "nope", "nah", "nahi", "nahin", "na", "nai", "not", "galat", "wrong", "incorrect",
    "नहीं", "ना",
}  # fmt: skip
UNSURE = ("pata nahi", "not sure", "dont know", "don't know", "maybe", "shayad")

QUESTION_WORDS = {
    "what", "how", "when", "where", "why", "which", "who", "is", "are", "can", "could", "do",
    "does", "will", "would", "should", "kya", "kitna", "kitni", "kitne", "kab", "kaise",
    "kaun", "kahan", "kyun", "kyu",
}  # fmt: skip

HINDI_MARKERS = {
    "hai", "hain", "nahi", "nahin", "kya", "mera", "meri", "mere", "mujhe", "mujhko", "karna",
    "karni", "karo", "kar", "chahiye", "chahta", "chahti", "theek", "thik", "haan", "aap",
    "aapka", "aapki", "kab", "kitna", "kitni", "kitne", "kaise", "hoon", "hu", "tha", "thi",
    "bhi", "abhi", "baad", "mein", "se", "ke", "ki", "ko", "wala", "acha", "accha", "achha",
    "ji", "kuch", "sab", "bahut", "lekin", "saal", "raha", "rahi", "gaya", "liya", "diya",
    "hum", "humein", "apna", "apni", "batao", "bataiye", "chalega", "pata", "kyun", "kyu",
    "maine", "kiya", "kiye", "lagbhag", "aaye", "aaya", "aayi", "wale", "hoga", "hogi", "yeh",
    "woh", "aur", "ka", "kaam", "naukri", "karunga", "karungi", "dekh", "rahe", "lunga",
}  # fmt: skip
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

NOT_NOW = (
    "not right now", "not now", "right now no", "later", "busy", "abhi nahi", "abhi nahin",
    "baad mein", "baad me", "next time", "some other time", "call later", "not today",
    "not at the moment", "abhi busy",
)  # fmt: skip
INTERESTED = (
    "yes", "still interested", "interested", "exploring", "haan", "sure", "ok", "okay",
    "interested hoon", "tell me", "go ahead", "ji",
)  # fmt: skip

# Choice answers: data point -> option -> words. "=word" matches only the whole message.
SYNONYMS: dict[str, dict[str, tuple[str, ...]]] = {
    "fee_fit": {
        "full_fee": (
            "full fee", "full fees", "full payment", "pay full", "pay the full", "one go",
            "one shot", "lump sum", "ek baar mein", "ek saath", "poori fees", "puri fees",
            "puri fee", "poori fee", "fee is fine", "fees is fine", "fee is ok", "fees are fine",
            "no problem with the fee", "affordable", "full fee theek hai",
        ),
        "emi": (
            "emi", "emis", "installment", "installments", "instalment", "instalments",
            "monthly", "kisht", "kishton", "emi chalega", "emi works", "emi is fine",
        ),
        "loan": ("loan", "education loan", "need a loan", "loan chahiye", "bank loan"),
        "cannot_afford": (
            "too expensive", "expensive", "costly", "can't afford", "cant afford",
            "cannot afford", "not affordable", "bahut mehenga", "mehenga", "mehnga",
            "mahenga", "zyada hai", "jyada hai", "afford nahi", "out of budget",
            "budget nahi", "too much",
        ),
    },
    "funding_source": {
        "employer": (
            "employer", "company", "my company", "office", "sponsor", "sponsored",
            "reimburse", "reimbursement", "company dega", "company degi",
        ),
        "self": (
            "myself", "self", "=me", "i will pay", "i'll pay", "my own", "own money",
            "khud", "main khud", "apne paise", "savings", "my savings",
        ),
        "family": (
            "family", "parents", "father", "mother", "papa", "mummy", "dad", "mom",
            "husband", "wife", "brother", "sister", "ghar wale", "gharwale",
        ),
        "loan_pending": ("loan", "education loan", "bank loan"),
        "unknown": ("not sure", "don't know", "dont know", "pata nahi"),
    },
    "decision_maker": {
        "self": (
            "myself", "self", "=me", "=i will", "i will decide", "i decide", "my decision",
            "my own decision", "i'll decide", "khud", "main khud", "khud lunga",
            "khud lungi", "mera decision",
        ),
        "self_with_family": (
            "with family", "with my family", "family ke saath", "family ke sath",
            "discuss with", "consult", "with my wife", "with my husband", "with parents",
            "with my parents", "family se baat", "ghar walon se", "family se puchh",
        ),
        "parents": (
            "parents decide", "parents", "father", "papa", "mummy", "dad", "mother", "mom",
            "mere papa", "ghar wale",
        ),
        "employer_pending": (
            "employer", "company", "manager", "boss", "hr approval", "approval", "office",
        ),
    },
    "decision_maker_reachable": {
        "in_conversation": (
            "=yes", "=haan", "will join", "join the call", "i am the one", "same person",
            "he will join", "she will join", "they will join",
        ),
        "reachable_later": ("later", "can be reached", "evening", "baad mein"),
        "not_involved": ("=no", "=nahi", "not involved", "not available"),
    },
    "career_goal": {
        "clear_goal": (
            "promotion", "career switch", "switch career", "career change", "change career",
            "change my job", "job switch", "switch job", "degree for a job",
            "job requirement", "job ke liye degree", "required for my job", "need the degree",
            "salary hike", "hike", "become a manager", "manager role", "career growth",
            "grow in my career", "growth", "better job", "government job", "govt job",
            "own business", "start a business", "family business", "go abroad",
        ),
        "upskilling": ("upskilling", "upskill", "skills", "learn", "learning", "knowledge",
                       "seekhna"),
        "none": ("no goal", "no specific", "nothing specific", "not sure", "just like that",
                 "pata nahi", "time pass", "timepass"),
    },
    "start_intake": {
        "within_3_months": (
            "immediately", "asap", "right away", "this month", "next month", "abhi",
            "jaldi", "as soon as possible", "=now", "next batch", "upcoming batch",
        ),
        "3_to_6_months": ("in a few months", "3 4 months", "few months"),
        "6_to_12_months": ("later", "baad mein", "baad me", "after some months"),
        "over_12_months": ("after a year", "after one year", "do saal baad", "after 2 years"),
        "undecided": ("not sure", "pata nahi", "undecided", "don't know", "dont know",
                      "decide nahi", "not decided"),
    },
    "next_step_request": {
        "callback_or_application": (
            "yes call me", "call me", "=yes", "=yeah", "=sure", "=ok", "=okay", "=haan", "=ha",
            "=han", "=ji", "please call", "call", "application", "apply", "application link",
            "admission form",
        ),
        "fees_or_details": (
            "send details", "details", "whatsapp", "brochure", "send info", "information",
            "fee details", "fees details", "details bhejo",
        ),
        "none": ("not now", "=no", "=nahi", "abhi nahi", "no thanks", "not yet", "=later"),
    },
}  # fmt: skip

# Negations that cancel a match: before ("not a loan") or after ("loan nahi chahiye")
NEG_BEFORE = {"not", "dont", "don't", "never", "without"}
NEG_AFTER = {"nahi", "nahin", "mat"}

# Qualifications (normalised words) -> level
QUALIFICATIONS: dict[str, tuple[str, ...]] = {
    "postgraduate": (
        "mba", "m com", "mcom", "m a", "msc", "m sc", "mca", "m tech", "mtech", "pgdm",
        "pgdba", "post graduate", "postgraduate", "post graduation", "postgraduation",
        "masters", "master's", "master", "pg", "llm", "m ed",
    ),
    "graduate": (
        "b com", "bcom", "ba", "b a", "bsc", "b sc", "bca", "bba", "bms", "b tech", "btech",
        "b e", "llb", "mbbs", "b pharm", "bpharm", "bds", "b ed", "graduate", "graduation",
        "graduated", "bachelor", "bachelors", "bachelor's", "degree", "ug",
    ),
    "diploma": ("diploma", "polytechnic", "iti"),
    "12th": (
        "12th", "xii", "hsc", "intermediate", "inter", "plus two", "+2", "higher secondary",
        "senior secondary", "twelfth", "class 12", "12th pass",
    ),
    "10th": ("10th", "ssc", "matric", "matriculation", "high school", "tenth", "class 10"),
}  # fmt: skip
QUAL_RANK = {"10th": 1, "12th": 2, "diploma": 2, "graduate": 3, "postgraduate": 4}
BELOW = {"graduate": "12th", "postgraduate": "graduate"}  # when still studying for it
FINAL_YEAR_WORDS = ("final year", "last semester", "final semester", "appearing", "pursuing")
IN_PROGRESS_WORDS = (
    "studying", "doing", "kar raha", "kar rahi", "chal raha", "1st year", "first year",
    "2nd year", "second year", "3rd year", "third year", "currently in",
)  # fmt: skip
COMPLETED_WORDS = (
    "completed", "complete", "did", "done", "passed", "pass", "graduated", "i have",
    "i am a", "i'm a", "kiya", "ki hai", "kar liya", "kar li", "kiya hai", "from",
)  # fmt: skip
TARGET_WORDS = {
    "want", "wanna", "interested", "interest", "join", "joining", "apply", "applying",
    "enquire", "enquired", "enquiry", "looking", "plan", "planning", "for", "about",
    "pursue", "consider", "considering",
}  # fmt: skip
TARGET_AFTER = ("karna", "karni", "karunga", "karungi", "chahta", "chahti")
SCHOOL_WORDS = QUALIFICATIONS["12th"] + QUALIFICATIONS["10th"]
DEGREE_WORDS = QUALIFICATIONS["graduate"] + QUALIFICATIONS["postgraduate"]
DISPLAY = {
    "b com": "B.Com", "bcom": "B.Com", "m com": "M.Com", "mcom": "M.Com", "b sc": "B.Sc",
    "bsc": "B.Sc", "m sc": "M.Sc", "msc": "M.Sc", "b a": "BA", "m a": "MA", "b tech": "B.Tech",
    "btech": "B.Tech", "m tech": "M.Tech", "mtech": "M.Tech", "b e": "B.E.", "b pharm": "B.Pharm",
    "bpharm": "B.Pharm", "b ed": "B.Ed", "m ed": "M.Ed", "plus two": "12th", "+2": "12th",
}  # fmt: skip
_YEAR = re.compile(r"\b(19[6-9]\d|20[0-4]\d)\b")

# Numbers
_NUM = r"(\d{1,3}(?:\.\d{1,2})?)"
_PCT = re.compile(_NUM + r"\s*(?:%|percent|per cent|pct|percentage|marks)")
_CGPA = re.compile(
    r"(\d{1,2}(?:\.\d{1,2})?)\s*(?:cgpa|gpa|cpi|sgpa|pointer)"
    r"|(?:cgpa|gpa|cpi|sgpa|pointer)\s*(?:of|is|was)?\s*(\d{1,2}(?:\.\d{1,2})?)"
)
_ANY_NUMBER = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,2})?)(?![\d.])")
_EXPERIENCE = re.compile(
    r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(years?|yrs?|yr|saal|sal|varsh|months?|mahine|mahina)\b(?!\s*old)"
)
_AGE = re.compile(
    r"(\d{2})\s*(?:years? old|yrs? old|yr old|saal ka|saal ki|y o)\b"
    r"|(?:age|aged|umar|umra)\s*(?:is|hai)?\s*(\d{2})\b"
)
EXPERIENCE_CONTEXT = (
    "experience", "exp", "working", "work", "worked", "job", "kaam", "naukri", "company",
    "industry", "sales", "field",
)  # fmt: skip
NO_EXPERIENCE = ("fresher", "no experience", "no work experience", "zero experience")
NOT_WORKING = (
    "not working",
    "no job",
    "unemployed",
    "naukri nahi",
    "kaam nahi",
    "student",
    "studying",
)
EXPERIENCE_REPLIES = {
    "not working": 0.0, "less than 2 years": 1.0, "2 5 years": 2.0, "5+ years": 5.0,
    "5 years": 5.0,
}  # fmt: skip

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4,
    "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9, "october": 10, "oct": 10, "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}  # fmt: skip

COURSE_TYPES = (
    "mba", "online mba", "executive mba", "bba", "pgdm", "pg diploma", "mca", "bca", "mcom",
    "m com", "bcom", "b com", "msc", "bsc", "certificate", "diploma", "pgdba", "masters",
    "bachelors", "dba", "phd", "degree", "post graduation", "graduation",
)  # fmt: skip
SPECIALISATIONS = (
    "marketing", "digital marketing", "finance", "financial management", "hr",
    "human resource", "human resources", "hrm", "operations", "information technology",
    "analytics", "business analytics", "data science", "data analytics",
    "international business", "healthcare", "hospital management", "logistics",
    "supply chain", "banking", "fintech", "retail", "general management",
    "entrepreneurship", "project management", "sales", "product management",
    "artificial intelligence", "cyber security", "accounting", "taxation", "agribusiness",
    "media", "aviation", "hospitality",
)  # fmt: skip
UPPER_ONLY = {"IT": "IT", "AI": "AI"}  # only when written in capitals ("it" is a word)
EXPLORING = (
    "not sure", "exploring", "explore", "confused", "options", "pata nahi", "decide nahi",
    "suggest", "kuch bhi", "undecided", "don't know", "dont know", "any course", "any",
)  # fmt: skip
SAME_AS_ENQUIRED = ("same", "this one", "the one i enquired", "same as before", "wahi")


# ---------------------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------------------
@dataclass
class Understanding:
    answers: list[Found] = field(default_factory=list)
    intent: str = "other"  # answer | question | objection | wants_person | stop | other
    language: str | None = None
    yes_no: bool | None = None
    conflict: bool = False  # the rules found two different answers for the current question
    question: str | None = None  # the student's own question
    objection: str | None = None  # the AI's objection type (Step 17b), checked in flow
    ai: str = "not_needed"  # not_needed | used | failed | off | skipped

    def answer_for(self, code: str | None) -> Found | None:
        return next((a for a in self.answers if a.code == code), None)


# ---------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------
def words_of(text: str | None) -> list[str]:
    return normalise(text).split()


def _spans(words: list[str], phrase: str) -> list[tuple[int, int]]:
    target = phrase.split()
    size = len(target)
    if not size:
        return []
    return [(i, i + size) for i in range(len(words) - size + 1) if words[i : i + size] == target]


def has_phrase(words: list[str], phrase: str) -> bool:
    return bool(_spans(words, phrase))


def _any(words: list[str], phrases) -> bool:
    return any(has_phrase(words, p) for p in phrases)


def detect_language(text: str | None) -> str | None:
    """'hi' for Hindi or Hinglish, 'en' for English, None when it can't tell (short replies)."""
    raw = text or ""
    if _DEVANAGARI.search(raw):
        return "hi"
    words = [w for w in words_of(raw) if w.isalpha()]
    if not words:
        return None
    markers = sum(1 for w in words if w in HINDI_MARKERS)
    if markers >= 2 or (markers == 1 and len(words) <= 3 and words[0] not in ("ok", "yes")):
        return "hi"
    if len(words) >= 4 and markers == 0:
        return "en"
    return None


def yes_no(text: str | None) -> bool | None:
    words = words_of(text)
    if not words or len(words) > 6 or _any(words, UNSURE):
        return None
    if words[0] in YES or (len(words) >= 2 and words[0] in ("ji", "yes") and words[1] in YES):
        return True
    if words[0] in NO:
        return False
    if _any(words, ("sahi hai", "that's right", "thats right", "is right", "is correct")):
        return True
    if _any(words, ("galat hai", "not right", "not correct", "that's wrong")):
        return False
    return None


def is_question(text: str | None) -> bool:
    raw = (text or "").strip()
    words = words_of(raw)
    if not words:
        return False
    return raw.endswith("?") or (words[0] in QUESTION_WORDS and len(words) >= 3)


def opening_reply(text: str | None) -> str | None:
    """Reply to 'Are you still exploring?': 'interested', 'not_now' or None."""
    words = words_of(text)
    if _any(words, NOT_NOW):
        return "not_now"
    if yes_no(text) is True or _any(words, INTERESTED):
        return "interested"
    return None


def _negated(words: list[str], start: int, end: int) -> bool:
    before = start - 1
    if before >= 1 and words[before] in ("a", "an", "the", "any"):
        before -= 1  # "not a loan"
    if before >= 0 and words[before] in NEG_BEFORE:
        return True
    return end < len(words) and words[end] in NEG_AFTER


# ---------------------------------------------------------------------------------------
# Choices
# ---------------------------------------------------------------------------------------
def _choice_phrases(point: PointInfo) -> dict[str, list[str]]:
    table: dict[str, list[str]] = {o.code: [] for o in point.options}
    for code, phrases in SYNONYMS.get(point.code, {}).items():
        if code in table:
            table[code].extend(phrases)
    for option in point.options:
        table[option.code].append(" ".join(words_of(option.label)))
        table[option.code].append(option.code.replace("_", " "))
    return table


def match_choice(point: PointInfo, text: str | None) -> tuple[str | None, bool]:
    """(option code, conflict). Longest match wins; a match inside a longer one is ignored."""
    words = words_of(text)
    if not words or not point.options:
        return None, False
    whole = " ".join(words)
    found: list[tuple[int, int, str]] = []
    for code, phrases in _choice_phrases(point).items():
        for phrase in phrases:
            if not phrase:
                continue
            if phrase.startswith("="):
                if whole == phrase[1:]:
                    found.append((0, len(words), code))
                continue
            for start, end in _spans(words, phrase):
                if not _negated(words, start, end):
                    found.append((start, end, code))
    kept = [
        f
        for f in found
        if not any(
            o is not f and o[0] <= f[0] and f[1] <= o[1] and (o[1] - o[0]) > (f[1] - f[0])
            for o in found
        )
    ]
    codes = {c for _, _, c in kept}
    if not codes:
        return None, False
    best = max(kept, key=lambda f: (f[1] - f[0], -f[0]))
    return best[2], len(codes) > 1


def is_quick_reply(point: PointInfo, text: str | None) -> bool:
    value = " ".join(words_of(text))
    return any(
        value == " ".join(words_of(reply))
        for question in point.questions.values()
        for reply in question.quick_replies
    )


# ---------------------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------------------
def _float(value: str) -> float:
    return float(value)


def read_percentage(text: str | None, *, current: bool) -> tuple[float, str] | None:
    """(number, how it was written). CGPA stays as written (the eligibility engine reviews it)."""
    value = normalise(text)
    words = value.split()
    if _any(words, SCHOOL_WORDS) and not _any(words, DEGREE_WORDS):
        return None  # "85% in 12th" is not the graduation percentage
    match = _CGPA.search(value)
    if match:
        number = _float(match.group(1) or match.group(2))
        if 0 < number <= 10:
            return number, f"{number:g} CGPA"
    match = _PCT.search(value)
    if match:
        number = _float(match.group(1))
        if 0 < number <= 100:
            return number, f"{number:g}%"
    if current:
        for match in _ANY_NUMBER.finditer(value):
            number = _float(match.group(1))
            if 0 < number <= 100:
                return number, f"{number:g}" + ("%" if number > 10 else "")
    return None


def read_experience(text: str | None, *, current: bool) -> tuple[float, str] | None:
    words = words_of(text)
    value = " ".join(words)
    if current and value in EXPERIENCE_REPLIES:
        return EXPERIENCE_REPLIES[value], value
    if _any(words, NO_EXPERIENCE) or (current and _any(words, NOT_WORKING)):
        return 0.0, "no work experience"
    match = _EXPERIENCE.search(value)
    if match and (current or _any(words, EXPERIENCE_CONTEXT)):
        number = _float(match.group(1))
        if match.group(2).startswith(("month", "mahin")):
            number = round(number / 12, 1)
        if 0 <= number <= 50:
            return number, match.group(0)
    if current:
        match = _ANY_NUMBER.search(value)
        if match and not _YEAR.search(value):
            number = _float(match.group(1))
            if 0 <= number <= 50:
                return number, f"{number:g} years"
    return None


def read_age(text: str | None, *, current: bool) -> int | None:
    value = normalise(text)
    match = _AGE.search(value)
    if match:
        number = int(match.group(1) or match.group(2))
        return number if 14 <= number <= 80 else None
    if current:
        match = _ANY_NUMBER.search(value)
        if match:
            number = _float(match.group(1))
            if 14 <= number <= 80 and number == int(number):
                return int(number)
    return None


# ---------------------------------------------------------------------------------------
# Qualification
# ---------------------------------------------------------------------------------------
def _is_target(words: list[str], start: int, end: int) -> bool:
    """'want to do an MBA', 'MBA karna hai': the course they want, not one they have."""
    before = set(words[max(0, start - 4) : start])
    if before & TARGET_WORDS:
        return True
    return any(w in TARGET_AFTER for w in words[end : end + 2])


def read_qualification(text: str | None, *, current: bool) -> tuple[str, str] | None:
    """(level, text to keep). Still studying for a degree -> the level below, marked
    'final year' or 'pursuing' so the eligibility engine knows."""
    words = words_of(text)
    if not words:
        return None
    value = " ".join(words)
    if not current:
        context = (
            _YEAR.search(value)
            or _PCT.search(value)
            or _CGPA.search(value)
            or _any(words, COMPLETED_WORDS)
            or _any(words, FINAL_YEAR_WORDS)
        )
        if not context:
            return None
    final = _any(words, FINAL_YEAR_WORDS)
    in_progress = final or _any(words, IN_PROGRESS_WORDS)
    found: list[tuple[int, str, str]] = []  # (rank, level, words)
    for level, phrases in QUALIFICATIONS.items():
        for phrase in phrases:
            for start, end in _spans(words, phrase):
                if _is_target(words, start, end):
                    continue
                found.append((QUAL_RANK[level], level, phrase))
    if current and not found and value in ("12", "10"):
        found.append((QUAL_RANK[f"{value}th"], f"{value}th", value))
    if not found:
        return None
    rank, level, phrase = max(found, key=lambda f: (f[0], len(f[2])))
    short = len(phrase) <= 4 and phrase.replace(" ", "").isalpha()
    label = DISPLAY.get(phrase) or (phrase.upper() if short else phrase.capitalize())
    if (
        in_progress
        and level in BELOW
        and not any(r == rank and _completed_near(words, p) for r, _, p in found)
    ):
        if final:
            return BELOW[level], f"{label} (final year)"
        return BELOW[level], f"{label} (pursuing)"
    return level, label


def _completed_near(words: list[str], phrase: str) -> bool:
    """'completed MBA' / 'MBA 2019': this degree itself is finished."""
    for start, end in _spans(words, phrase):
        if _any(words[max(0, start - 2) : start], COMPLETED_WORDS):
            return True
        if _YEAR.search(" ".join(words[end : end + 2])):
            return True
    return False


# ---------------------------------------------------------------------------------------
# Planned start
# ---------------------------------------------------------------------------------------
def months_until(month: int, today: date, year: int | None = None) -> int:
    if year:
        return (year - today.year) * 12 + month - today.month
    return (month - today.month) % 12


def start_option(months: int) -> str:
    if months <= 3:
        return "within_3_months"
    if months <= 6:
        return "3_to_6_months"
    if months <= 12:
        return "6_to_12_months"
    return "over_12_months"


def read_start(point: PointInfo, text: str | None, today: date) -> tuple[str | None, bool]:
    words = words_of(text)
    for index, word in enumerate(words):
        month = MONTHS.get(word)
        if month is None:
            continue
        after_preposition = index > 0 and words[index - 1] in ("in", "from", "by")
        if word == "may" and not (len(words) <= 3 or after_preposition):
            continue  # "I may start..." is not the month
        years = [int(y) for y in _YEAR.findall(" ".join(words))]
        months = months_until(month, today, years[0] if years else None)
        if not years and has_phrase(words, "next year") and month > today.month:
            months += 12
        if months < 0:
            continue
        code = start_option(months)
        return (code if point.option(code) else None), False
    return match_choice(point, text)


# ---------------------------------------------------------------------------------------
# Which course
# ---------------------------------------------------------------------------------------
def find_specialisation(text: str | None, setup: Setup) -> str | None:
    raw = text or ""
    words = words_of(raw)
    names = list(setup.specialisations) + list(SPECIALISATIONS)
    best = None
    for name in names:
        phrase = " ".join(words_of(name))
        if phrase and has_phrase(words, phrase) and (best is None or len(phrase) > len(best)):
            best = phrase
    if best:
        return best.title() if len(best) > 3 else best.upper()
    for token, label in UPPER_ONLY.items():
        if re.search(rf"\b{token}\b", raw):
            return label
    return None


def read_course_clarity(
    point: PointInfo, text: str | None, setup: Setup
) -> tuple[str | None, str | None]:
    """(option code, specialisation)."""
    words = words_of(text)
    if not words:
        return None, None
    specialisation = find_specialisation(text, setup)
    courses = list(COURSE_TYPES) + [" ".join(words_of(c)) for c in setup.course_words]
    has_course = _any(words, [c for c in courses if c])
    exploring = _any(words, EXPLORING)
    if exploring and not has_course and not specialisation:
        code = "exploring"
    elif specialisation and (has_course or setup.programme_code):
        code = "programme_and_specialisation"
    elif has_course or specialisation or _any(words, SAME_AS_ENQUIRED):
        code = "course_type_only"
    else:
        code, _ = match_choice(point, text)
    return (code if point.option(code) else None), specialisation


# ---------------------------------------------------------------------------------------
# One data point
# ---------------------------------------------------------------------------------------
def read_point(
    point: PointInfo, text: str, setup: Setup, today: date, *, current: bool
) -> tuple[list[Found], bool]:
    """Answers for one data point (+ conflict). current = this is the question just asked."""
    quick = current and is_quick_reply(point, text)
    confidence = 1.0 if quick else 0.95 if current else 0.85
    how = "quick_reply" if quick else "rules"
    code = point.code

    if code == DP_QUALIFICATION:
        result = read_qualification(text, current=current)
        if result and point.option(result[0]):
            return [
                Found(code, option_code=result[0], text=result[1], confidence=confidence, how=how)
            ], False
        return [], False
    if code == DP_GRADUATION:
        pct = read_percentage(text, current=current)
        return (
            [Found(code, number=pct[0], text=pct[1], confidence=confidence, how=how)] if pct else []
        ), False
    if code == DP_EXPERIENCE:
        years = read_experience(text, current=current)
        return (
            [Found(code, number=years[0], text=years[1], confidence=confidence, how=how)]
            if years
            else []
        ), False
    if code == DP_AGE:
        age = read_age(text, current=current)
        return (
            [Found(code, number=float(age), text=f"{age}", confidence=confidence, how=how)]
            if age is not None
            else []
        ), False
    if not current:
        return [], False  # other questions only when asked

    if code == DP_COURSE_CLARITY and point.value_type == "choice":
        option, specialisation = read_course_clarity(point, text, setup)
        found = []
        if option:
            found.append(
                Found(code, option_code=option, text=_clip(text), confidence=confidence, how=how)
            )
        if specialisation and DP_SPECIALISATION in setup.points:
            found.append(Found(DP_SPECIALISATION, text=specialisation, confidence=0.9))
        return found, False
    if code == DP_START and point.value_type == "choice":
        option, conflict = read_start(point, text, today)
        return (
            [Found(code, option_code=option, text=_clip(text), confidence=confidence, how=how)]
            if option
            else []
        ), conflict
    if point.value_type == "choice":
        option, conflict = match_choice(point, text)
        if option:
            return [
                Found(
                    code,
                    option_code=option,
                    text=_clip(text),
                    confidence=confidence if not conflict else 0.7,
                    how=how,
                )
            ], conflict
        return [], False
    if point.value_type == "number":
        match = _ANY_NUMBER.search(normalise(text))
        if match:
            return [
                Found(
                    code,
                    number=_float(match.group(1)),
                    text=_clip(text),
                    confidence=confidence,
                    how=how,
                )
            ], False
        return [], False
    if point.value_type == "boolean":
        answer = yes_no(text)
        if answer is not None:
            return [
                Found(code, text="yes" if answer else "no", confidence=confidence, how=how)
            ], False
        return [], False
    if point.value_type == "text":
        if yes_no(text) is not None or is_question(text) or len(words_of(text)) == 0:
            return [], False
        return [Found(code, text=_clip(text), confidence=confidence, how=how)], False
    return [], False  # dates: left to the AI


def _clip(text: str | None) -> str | None:
    value = " ".join((text or "").split())
    return value[:MAX_TEXT] or None


def understand_rules(
    text: str, setup: Setup, today: date, *, current: str | None = None
) -> Understanding:
    result = Understanding(language=detect_language(text), yes_no=yes_no(text))
    current_point = setup.points.get(current) if current else None
    if current_point:
        found, result.conflict = read_point(current_point, text, setup, today, current=True)
        result.answers.extend(found)
    for point in setup.ordered():
        if point.code == current or point.dimension != DIM_ELIGIBILITY:
            continue
        found, _ = read_point(point, text, setup, today, current=False)
        result.answers.extend(f for f in found if not result.answer_for(f.code))
    if is_question(text) and not (current_point and result.answer_for(current)):
        result.intent = "question"
        result.question = _clip(text)
    elif result.answers:
        result.intent = "answer"
    return result


def needs_ai(text: str, understanding: Understanding, current: str | None) -> bool:
    """Ask the AI only when the question asked was not answered (or the rules disagree)."""
    if not current or understanding.intent == "question":
        return False
    if understanding.conflict:
        return True
    if understanding.answer_for(current):
        return False
    words = [w for w in words_of(text) if any(ch.isalpha() for ch in w)]
    if not words:
        return False
    return not (len(words) == 1 and (words[0] in YES or words[0] in NO or len(words[0]) <= 3))


# ---------------------------------------------------------------------------------------
# AI fallback
# ---------------------------------------------------------------------------------------
class AiAnswer(BaseModel):
    data_point: str = Field(default="", description="A data point code from the list")
    option_code: str | None = Field(default=None, description="For choice data points")
    number: float | None = Field(default=None, description="For number data points")
    text: str | None = Field(default=None, description="Short text: as the student wrote it")
    confidence: float = Field(default=0, ge=0, le=1)


class AiUnderstanding(BaseModel):
    language: str = Field(default="en", description="en, hi (Hindi or Hinglish) or other")
    intent: str = Field(
        default="other",
        description="answer, question, objection, wants_person, stop or other",
    )
    answers: list[AiAnswer] = Field(default_factory=list)
    question: str | None = Field(default=None, description="The student's own question, short")
    objection: str | None = Field(
        default=None,
        description="fees, time, recognition, online_value, placement, family or thinking",
    )


AI_INTENTS = {"answer", "question", "objection", "wants_person", "stop", "other"}
NUMBER_RANGES = {DP_GRADUATION: (0, 100), DP_EXPERIENCE: (0, 50), DP_AGE: (14, 80)}


def ai_points_listing(points: list[PointInfo]) -> str:
    lines = []
    for point in points:
        line = f"- {point.code} ({point.value_type}): {point.label}"
        if point.hint:
            line += f". {point.hint}"
        if point.options:
            line += " Options: " + ", ".join(f"{o.code} = {o.label}" for o in point.options)
        lines.append(line)
    return "\n".join(lines)


def ai_prompt_values(
    text: str, setup: Setup, current: str | None, open_codes: list[str], today: date, language: str
) -> dict[str, str]:
    point = setup.points.get(current) if current else None
    asked = "(nothing specific)"
    if point:
        question = point.question(language)
        asked = f"{point.code}: {question.text if question else point.label}"
    points = [setup.points[c] for c in open_codes if c in setup.points]
    if point and point not in points:
        points.insert(0, point)
    return {
        "today": today.isoformat(),
        "question": asked,
        "points": ai_points_listing(points) or "(none)",
        "message": " ".join(text.split())[:1000],
    }


def apply_ai(data: AiUnderstanding, setup: Setup, allowed: set[str]) -> Understanding:
    """Keep only answers that fit the setup: known data point, listed option, sane number."""
    result = Understanding(ai="used")
    language = (data.language or "").strip().lower()
    result.language = language if language in ("en", "hi") else None
    intent = (data.intent or "other").strip().lower()
    result.intent = intent if intent in AI_INTENTS else "other"
    result.question = _clip(data.question) if data.question else None
    objection = (data.objection or "").strip().lower()
    result.objection = objection or None
    for answer in data.answers:
        code = (answer.data_point or "").strip()
        point = setup.points.get(code)
        if point is None or code not in allowed or answer.confidence < AI_MIN_CONFIDENCE:
            continue
        if result.answer_for(code):
            continue
        confidence = min(answer.confidence, AI_MAX_CONFIDENCE)
        text = _clip(answer.text)
        if point.value_type == "choice":
            option = (answer.option_code or "").strip()
            if not point.option(option):
                continue
            result.answers.append(
                Found(code, option_code=option, text=text, confidence=confidence, how="ai")
            )
        elif point.value_type == "number":
            if answer.number is None:
                continue
            low, high = NUMBER_RANGES.get(code, (0, 10_000_000))
            if not low <= answer.number <= high:
                continue
            result.answers.append(
                Found(code, number=float(answer.number), text=text, confidence=confidence, how="ai")
            )
        elif text:
            result.answers.append(Found(code, text=text, confidence=confidence, how="ai"))
    if result.answers and result.intent == "other":
        result.intent = "answer"
    return result
