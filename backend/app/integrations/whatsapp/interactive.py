"""Turn the agent's quick replies into WhatsApp buttons or a list (no network, no database).

WhatsApp limits (Cloud API): up to 3 reply buttons with titles of at most 20 characters, or a
list of up to 10 rows with titles of at most 24 characters; the text above them at most 1024
characters. Options that do not fit become a numbered text ("Reply with a number"), and a
reply of just that number is read as the option (see option_for_number).

Each button / row id is the option's own text, so a tap reaches the agent exactly like a tap
in the test console.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_BUTTONS, BUTTON_TITLE = 3, 20
MAX_ROWS, ROW_TITLE = 10, 24
MAX_BODY = 1024
MAX_ID = 200
LIST_BUTTON = "Choose"
NUMBER_PROMPT = "Reply with a number:"


@dataclass(frozen=True)
class Outgoing:
    kind: str  # text | buttons | list
    text: str
    interactive: dict[str, Any] | None = None
    numbered: tuple[str, ...] = field(default=())  # the options of a numbered text


def _fits(options: list[str], limit: int) -> bool:
    return all(0 < len(o) <= limit and len(o) <= MAX_ID for o in options)


def build(text: str, options: list[str] | tuple[str, ...] | None) -> Outgoing:
    body = (text or "").strip()
    options = [o.strip() for o in (options or []) if o and o.strip()]
    options = list(dict.fromkeys(options))  # WhatsApp needs unique ids
    if not options:
        return Outgoing("text", body)
    if len(body) <= MAX_BODY and body:
        if len(options) <= MAX_BUTTONS and _fits(options, BUTTON_TITLE):
            return Outgoing(
                "buttons",
                body,
                {
                    "type": "button",
                    "body": {"text": body},
                    "action": {
                        "buttons": [
                            {"type": "reply", "reply": {"id": o, "title": o}} for o in options
                        ]
                    },
                },
            )
        if len(options) <= MAX_ROWS and _fits(options, ROW_TITLE):
            return Outgoing(
                "list",
                body,
                {
                    "type": "list",
                    "body": {"text": body},
                    "action": {
                        "button": LIST_BUTTON,
                        "sections": [{"rows": [{"id": o, "title": o} for o in options]}],
                    },
                },
            )
    lines = [body, "", NUMBER_PROMPT] + [f"{i}. {o}" for i, o in enumerate(options, 1)]
    return Outgoing("text", "\n".join(lines).strip(), numbered=tuple(options))


def option_for_number(
    reply: str | None, numbered: list[str] | tuple[str, ...] | None
) -> str | None:
    """ "2" or "2." or " 2 " -> the second option of a numbered text; anything else -> None."""
    if not reply or not numbered:
        return None
    value = reply.strip().rstrip(".)")
    if not value.isdigit():
        return None
    index = int(value)
    return numbered[index - 1] if 1 <= index <= len(numbered) else None
