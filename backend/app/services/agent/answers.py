"""Answers from the knowledge base, and the checks every answer must pass (Step 17b).

The AI writes a short answer from the passages it is given, and says which ones it used.
Before anything is sent, code checks it:
  - it cites at least one of the passages it was given
  - every number in it (fees, months, percentages, years) appears in a cited passage,
    so a made-up fee can never reach a student
  - no promise words (guarantee, assured, discount, scholarship, waiver, 100% placement)
  - it is short (a chat message, not an essay)
A failed check means the question is noted for the counsellor instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.services.kb_words import STOP_WORDS

ANSWERED = "answered"
NO_ANSWER = "no_answer"  # no passages, or the passages don't answer it
BLOCKED = "blocked"  # the AI's answer failed a check
FAILED = "failed"  # the AI call failed
OFF = "off"  # no AI (fake provider) or answers switched off
SKIPPED = "skipped"  # this message already used its AI calls
MISSES = (NO_ANSWER, BLOCKED)  # count towards "could not answer"

MAX_ANSWER_CHARS = 600
MAX_PASSAGE_CHARS = 1500
PROMISE_WORDS = (
    "guarantee", "guaranteed", "guarantees", "assured", "assure", "100% placement",
    "100% job", "100 percent placement", "discount", "discounts", "scholarship",
    "scholarships", "waiver", "waive", "pakka", "admission confirmed", "confirm your admission",
)  # fmt: skip
_NUMBER = re.compile(r"(?<!\d)(?<!\d\.)(?<!\d,)\d[\d,]*(?:\.\d+)?")
_WORD = re.compile(r"[a-z0-9ऀ-ॿ]+")
FEE_WORDS = ("₹", "rs", "inr", "fee", "fees", "emi", "lakh", "instalment", "installment")


@dataclass(frozen=True)
class Passage:
    chunk_id: int
    document_id: int
    title: str
    content: str
    section: str | None = None
    page: int | None = None

    def source(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "title": self.title,
            "section": self.section,
            "page": self.page,
        }


@dataclass
class KbAnswer:
    status: str
    text: str = ""
    sources: list[dict] = field(default_factory=list)
    reason: str | None = None  # why it was blocked / not answered
    calls: int = 0  # AI calls made for it

    @property
    def answered(self) -> bool:
        return self.status == ANSWERED

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "sources": self.sources,
            "reason": self.reason,
        }


class AiAnswerOut(BaseModel):
    answerable: bool = Field(default=False, description="false when the passages don't answer")
    answer: str = Field(default="", description="2-3 short sentences from the passages only")
    used_passages: list[int] = Field(
        default_factory=list, description="numbers of the passages used, e.g. [1, 3]"
    )


def language_name(language: str) -> str:
    return "Hinglish (Hindi written in Roman letters)" if language == "hi" else "English"


def passages_listing(passages: list[Passage]) -> str:
    lines = []
    for number, passage in enumerate(passages, start=1):
        head = f"[{number}] {passage.title}"
        if passage.section:
            head += f" - {passage.section}"
        lines.append(head + "\n" + " ".join(passage.content.split())[:MAX_PASSAGE_CHARS])
    return "\n\n".join(lines)


def prompt_values(
    message: str,
    passages: list[Passage],
    *,
    language: str,
    brand: str,
    programme: str | None,
    objection: str | None = None,
) -> dict[str, str]:
    if objection:
        task = (
            f"The student has a worry ({objection.replace('_', ' ')}). Share the facts from "
            "the passages that help with this worry"
            + (" (for fees: EMI, instalment and loan options)." if objection == "fees" else ".")
        )
    else:
        task = "Answer the student's question."
    return {
        "brand": brand,
        "programme": programme or "our programmes",
        "language": language_name(language),
        "task": task,
        "message": " ".join(message.split())[:1000],
        "passages": passages_listing(passages),
    }


def numbers_in(text: str) -> set[float]:
    values = set()
    for token in _NUMBER.findall(text or ""):
        try:
            values.add(float(token.replace(",", "")))
        except ValueError:
            continue
    return values


def check(data: AiAnswerOut, passages: list[Passage]) -> KbAnswer:
    """The AI's answer, accepted or not, with the reason."""
    answer = " ".join((data.answer or "").split())
    if not data.answerable or not answer:
        return KbAnswer(NO_ANSWER, reason="the passages do not answer it")
    used = sorted({n for n in data.used_passages if isinstance(n, int)})
    cited = [passages[n - 1] for n in used if 1 <= n <= len(passages)]
    if not cited or len(cited) != len(used):
        return KbAnswer(BLOCKED, reason="no valid passage cited")
    if len(answer) > MAX_ANSWER_CHARS:
        return KbAnswer(BLOCKED, reason="too long")
    lowered = answer.lower()
    for word in PROMISE_WORDS:
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", lowered):
            return KbAnswer(BLOCKED, reason=f"promise word '{word}'")
    allowed = set()
    for passage in cited:
        allowed |= numbers_in(passage.content) | numbers_in(passage.title)
    unknown = sorted(n for n in numbers_in(answer) if n not in allowed)
    if unknown:
        shown = ", ".join(f"{n:g}" for n in unknown[:3])
        return KbAnswer(BLOCKED, reason=f"number not in the passages: {shown}")
    return KbAnswer(ANSWERED, text=answer, sources=[p.source() for p in cited])


def about_fees(text: str) -> bool:
    words = set(_WORD.findall((text or "").lower()))
    return "₹" in (text or "") or bool(words & set(FEE_WORDS))


def key_words(text: str | None) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if w not in STOP_WORDS and len(w) > 1}


def same_question(a: str | None, b: str | None) -> bool:
    """Roughly the same question (half or more of the meaningful words shared)."""
    first, second = key_words(a), key_words(b)
    if not first or not second:
        return False
    return len(first & second) / len(first | second) >= 0.5


# ---------------------------------------------------------------------------------------
# Translating a question that has no text in the student's language
# ---------------------------------------------------------------------------------------
class TranslationOut(BaseModel):
    text: str = Field(default="", description="the translated question")


def check_translation(original: str, data: TranslationOut) -> str | None:
    """The translation, or None when it can't be trusted (empty, far too long, numbers changed)."""
    text = " ".join((data.text or "").split())
    if not text or len(text) > 3 * len(original) + 40:
        return None
    if numbers_in(text) != numbers_in(original):
        return None
    return text
