"""Cutting extracted text into searchable pieces (Step 15).

- A piece is about KB_CHUNK_TOKENS tokens; the next piece repeats about KB_CHUNK_OVERLAP
  tokens of the previous one, so a sentence at the border is found from both sides.
- Pieces never mix two sections (the section name is stored with the piece and searched too).
- An FAQ question with its answer is always one piece, and so is a small table.
- Token counts are estimated (about 4 characters per token), which is close enough for sizing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from app.services.kb_extract import Block

_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+|\n+")


def estimate_tokens(text: str) -> int:
    return max(1, round(len(text) / 4))


@dataclass
class Piece:
    content: str
    page: int | None
    section: str | None
    kind: str  # text | faq | table
    token_count: int


def _units(text: str, limit: int) -> list[str]:
    """Sentences (and lines), each at most `limit` tokens (long ones are cut on words)."""
    units: list[str] = []
    for sentence in (s.strip() for s in _SENTENCE_END.split(text)):
        if not sentence:
            continue
        if estimate_tokens(sentence) <= limit:
            units.append(sentence)
            continue
        words, current = sentence.split(), []
        for word in words:
            if current and estimate_tokens(" ".join([*current, word])) > limit:
                units.append(" ".join(current))
                current = []
            current.append(word)
        if current:
            units.append(" ".join(current))
    return units


def _pack(units: list[tuple[str, int | None]], section, kind, size, overlap) -> list[Piece]:
    pieces: list[Piece] = []
    current: list[tuple[str, int | None]] = []
    new_since_overlap = False

    def emit():
        text = " ".join(u for u, _ in current)
        pieces.append(Piece(text, current[0][1], section, kind, estimate_tokens(text)))

    for unit in units:
        if current and estimate_tokens(" ".join(u for u, _ in [*current, unit])) > size:
            emit()
            kept: list[tuple[str, int | None]] = []  # the overlap: last sentences of the piece
            for item in reversed(current):
                if estimate_tokens(" ".join(u for u, _ in [item, *kept])) > overlap:
                    break
                kept.insert(0, item)
            if kept and estimate_tokens(" ".join(u for u, _ in [*kept, unit])) > size:
                kept = []  # overlap + a long sentence would be too big: no overlap here
            current = kept
            new_since_overlap = False
        current.append(unit)
        new_since_overlap = True
    if current and new_since_overlap:
        emit()
    return pieces


def chunk(blocks: Iterable[Block], *, size: int = 400, overlap: int = 60) -> list[Piece]:
    overlap = min(overlap, size // 2)
    pieces: list[Piece] = []
    group: list[Block] = []

    def flush():
        if not group:
            return
        units = [(u, b.page) for b in group for u in _units(b.text, size)]
        pieces.extend(_pack(units, group[0].section, "text", size, overlap))
        group.clear()

    for block in blocks:
        whole = block.kind == "faq" or (
            block.kind == "table" and estimate_tokens(block.text) <= size
        )
        if whole:
            flush()
            pieces.append(
                Piece(
                    block.text, block.page, block.section, block.kind, estimate_tokens(block.text)
                )
            )
            continue
        if group and block.section != group[0].section:
            flush()
        group.append(block)
    flush()
    return pieces
