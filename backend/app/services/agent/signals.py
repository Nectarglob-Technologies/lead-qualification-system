"""Stop, wrong number, not interested and "I want a person", from fixed word lists.

Checked first on every student message, before any AI, so they work when the AI is down.
English, Hindi (Devanagari) and Hinglish. Careful with look-alikes:
    "stop"                  -> stop            "don't stop" / "band mat karo" -> nothing
    "I had to stop my studies in 2015"        -> nothing (a bare "stop" counts only in short
                                                messages)
    "not interested"        -> not interested  "not interested in a loan" -> nothing
    "call me" / "counsellor se baat karni hai" -> wants a person;  "don't call me" -> nothing
"""

from __future__ import annotations

import re
from dataclasses import dataclass

STOP = "stop"
WRONG_NUMBER = "wrong_number"
NOT_INTERESTED = "not_interested"
HUMAN = "human"

_KEEP = re.compile(r"[^0-9a-zऀ-ॿ'+%.]+")
_DOTS = re.compile(r"(?<![0-9])\.|\.(?![0-9])")  # dots that are not decimal points

NEGATORS = {"dont", "don't", "not", "never", "mat", "na", "nahi", "nahin", "mt", "no"}
NEGATOR_PAIRS = {("do", "not"), ("please", "dont"), ("please", "don't")}
AFTER_NEGATORS = {"mat", "mt"}  # Hindi: "band mat karo"

STOP_ANYWHERE = (
    "unsubscribe",
    "opt out",
    "optout",
    "stop messaging",
    "stop messages",
    "stop sending",
    "stop texting",
    "stop contacting",
    "stop calling",
    "stop whatsapp",
    "dont message",
    "don't message",
    "do not message",
    "dont contact",
    "don't contact",
    "do not contact",
    "dont text",
    "don't text",
    "do not text",
    "remove my number",
    "remove me",
    "leave me alone",
    "no more messages",
    "band karo",
    "band kro",
    "band kar do",
    "band kardo",
    "message mat karo",
    "message mat bhejo",
    "messages mat bhejo",
    "msg mat karo",
    "msg mat bhejo",
    "mat bhejo",
    "pareshan mat karo",
    "pareshaan mat karo",
    "message band",
    "messages band",
    "msg band",
)
STOP_SHORT = ("stop", "stop it", "please stop", "stop please", "band")  # whole short message
STOP_DEVANAGARI = ("बंद करो", "बंद कर दो", "मैसेज मत", "परेशान मत", "मत भेजो")

WRONG_NUMBER_PHRASES = (
    "wrong number",
    "wrong no",
    "wrong num",
    "wrong person",
    "galat number",
    "galat no",
    "galat nmbr",
    "didnt enquire",
    "didn't enquire",
    "did not enquire",
    "never enquired",
    "never applied",
    "maine enquiry nahi",
    "maine koi enquiry nahi",
    "mera number nahi",
)
WRONG_NUMBER_DEVANAGARI = ("गलत नंबर", "गलत नम्बर")

NOT_INTERESTED_PHRASES = (
    "not interested",
    "no longer interested",
    "not intrested",
    "not intersted",
    "no interest",
    "interest nahi",
    "interested nahi",
    "intrest nahi",
    "koi interest nahi",
    "interest nahin",
    "interested nahin",
)
ENROLLED_ELSEWHERE_PHRASES = (
    "already enrolled",
    "already joined",
    "already took admission",
    "already taken admission",
    "joined another",
    "admission le liya",
    "admission le li",
    "admission ho gaya",
    "kahin aur admission",
)
NOT_INTERESTED_DEVANAGARI = ("रुचि नहीं", "इंटरेस्ट नहीं")
# "not interested in X" is a signal only when X is the course itself
COURSE_OBJECTS = {
    "this",
    "it",
    "the",
    "course",
    "courses",
    "programme",
    "programmes",
    "program",
    "programs",
    "mba",
    "bba",
    "studying",
    "study",
    "studies",
    "anything",
    "any",
    "admission",
    "online",
    "your",
    "you",
    "yangpoo",
}

HUMAN_PHRASES = (
    "talk to a person",
    "talk to someone",
    "talk to a human",
    "talk to human",
    "speak to a person",
    "speak to someone",
    "speak with someone",
    "real person",
    "human being",
    "talk to a counsellor",
    "talk to counsellor",
    "talk to a counselor",
    "talk to counselor",
    "speak to a counsellor",
    "speak to counsellor",
    "connect me",
    "want to talk",
    "call me",
    "give me a call",
    "call karo",
    "call kar do",
    "call kardo",
    "call kijiye",
    "call kariye",
    "phone karo",
    "phone kar do",
    "baat karni hai",
    "baat karna hai",
    "baat karwa do",
    "baat karwao",
    "counsellor se baat",
    "counselor se baat",
    "kisi se baat",
)
HUMAN_DEVANAGARI = ("बात करनी है", "कॉल करो", "फोन करो")


@dataclass(frozen=True)
class Signal:
    kind: str  # stop | wrong_number | not_interested | human
    reason: str  # what to record (e.g. opted_out, enrolled_elsewhere)
    phrase: str  # the words that matched


def normalise(text: str | None) -> str:
    value = (text or "").lower().replace("’", "'").replace("‘", "'")
    value = _DOTS.sub(" ", value)
    return " ".join(_KEEP.sub(" ", value).split())


def _occurrences(words: list[str], phrase: str) -> list[int]:
    """Start positions (word index) of a phrase in the message."""
    target = phrase.split()
    size = len(target)
    return [i for i in range(len(words) - size + 1) if words[i : i + size] == target]


def _negated(words: list[str], start: int) -> bool:
    if start >= 1 and words[start - 1] in NEGATORS:
        return True
    return start >= 2 and (words[start - 2], words[start - 1]) in NEGATOR_PAIRS


def _find(words: list[str], phrases) -> tuple[str, int] | None:
    for phrase in phrases:
        size = len(phrase.split())
        for start in _occurrences(words, phrase):
            if _negated(words, start):
                continue
            if start + size < len(words) and words[start + size] in AFTER_NEGATORS:
                continue  # "message band mat karo" = don't stop
            return phrase, start
    return None


def _not_interested(words: list[str]) -> str | None:
    for phrase in NOT_INTERESTED_PHRASES:
        size = len(phrase.split())
        for start in _occurrences(words, phrase):
            after = words[start + size : start + size + 2]
            about_other = len(after) == 2 and after[1] not in COURSE_OBJECTS
            if after and after[0] in ("in", "for") and about_other:
                continue  # "not interested in a loan": not about the course
            before = words[max(0, start - 2) : start]
            if (
                len(before) == 2
                and before[1] in ("mein", "me", "main", "ke", "ki")
                and before[0] not in COURSE_OBJECTS
            ):
                continue  # "loan mein interest nahi"
            return phrase
    return None


def detect(text: str | None) -> Signal | None:
    raw = (text or "").strip()
    if not raw:
        return None
    for phrase in STOP_DEVANAGARI:
        if phrase in raw:
            return Signal(STOP, "opted_out", phrase)
    for phrase in WRONG_NUMBER_DEVANAGARI:
        if phrase in raw:
            return Signal(WRONG_NUMBER, "wrong_number", phrase)
    for phrase in NOT_INTERESTED_DEVANAGARI:
        if phrase in raw:
            return Signal(NOT_INTERESTED, "not_interested", phrase)

    value = normalise(raw)
    words = value.split()
    if not words:
        return None
    found = _find(words, STOP_ANYWHERE)
    if found:
        return Signal(STOP, "opted_out", found[0])
    if len(words) <= 4:
        found = _find(words, STOP_SHORT)
        if found:
            return Signal(STOP, "opted_out", found[0])
    found = _find(words, WRONG_NUMBER_PHRASES)
    if found:
        return Signal(WRONG_NUMBER, "wrong_number", found[0])
    found = _find(words, ENROLLED_ELSEWHERE_PHRASES)
    if found:
        return Signal(NOT_INTERESTED, "enrolled_elsewhere", found[0])
    phrase = _not_interested(words)
    if phrase:
        return Signal(NOT_INTERESTED, "not_interested", phrase)
    for phrase in HUMAN_DEVANAGARI:
        if phrase in raw:
            return Signal(HUMAN, "asked_for_person", phrase)
    found = _find(words, HUMAN_PHRASES)
    if found:
        return Signal(HUMAN, "asked_for_person", found[0])
    return None
