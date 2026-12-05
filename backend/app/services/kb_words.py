"""The word part of a knowledge-base question (Step 15). No database code here.

The database function's word search (websearch_to_tsquery) needs EVERY word to be present,
small ones too. keyword_query() keeps the meaningful words and joins them with "or", so a
piece matching more of them still ranks higher, but one missing "and" or "ka" is not lost.
"""

from __future__ import annotations

import re

MAX_TERMS = 16

# Filler words left out of the word search (English, Hindi in Latin letters / Hinglish).
_STOP_TEXT = """
a an and are as at be been but by can could do does did for from had has have how i if in
into is it its me my of on or our please so tell than that the their them then there these
they this to us was we what when where which who why will with would you your yours about
any some much many also just get know want need give send share
ka ki ke ko kya kyaa hai hain ho hota hoti hote tha thi mein mai main se par pe aur
bhi toh na nahi nahin hi koi kuch kaise kaisa kaisi kitna kitni kitne kab kahan kyun
yeh ye woh wo ek mujhe mera meri mere hum ham aap apna apni batao bataiye bata sakte
sakta sakti chahiye karna karo kar hua raha rahi rahe wala wali wale liye
"""
STOP_WORDS = frozenset(_STOP_TEXT.split())
_WORD = re.compile(r"[\wऀ-ॿ]+", re.UNICODE)


def keyword_query(question: str) -> str:
    """The meaningful words of a question, joined with 'or' for websearch_to_tsquery."""
    words = [w.lower() for w in _WORD.findall(question or "")]
    terms: list[str] = []
    for word in words:
        if word in STOP_WORDS or (len(word) < 2 and not word.isdigit()) or word in terms:
            continue
        terms.append(word)
    if not terms:  # only filler words: search for them rather than nothing
        terms = list(dict.fromkeys(w for w in words if len(w) > 1))
    return " or ".join(terms[:MAX_TERMS])


def vector_literal(vector: list[float]) -> str:
    """An embedding as pgvector text: [0.1,-0.2,...]."""
    return "[" + ",".join(f"{v:.7g}" for v in vector) + "]"
