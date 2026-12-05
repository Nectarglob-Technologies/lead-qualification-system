"""Reading messages of the LQA folder (no database, no network).

A message is ours only when its subject carries "[<tag> #<ref>]" (replies keep it after
"RE:"). Anything else is skipped and never saved. Bounces ("Undeliverable", delivery
failure reports from postmaster / mailer-daemon / Microsoft Exchange) are told apart from
replies by the sender and subject.
"""

from __future__ import annotations

import re

BOUNCE_SUBJECTS = (
    "undeliverable",
    "delivery has failed",
    "delivery status notification",
    "mail delivery failed",
    "returned mail",
    "failure notice",
    "message not delivered",
    "nicht zustellbar",
)
BOUNCE_SENDERS = ("postmaster@", "mailer-daemon@", "microsoftexchange")
QUOTE_MARKERS = (
    re.compile(r"^-{2,}\s*original message\s*-{2,}", re.IGNORECASE),
    re.compile(r"^from:\s.+", re.IGNORECASE),
    re.compile(r"^on .+wrote:\s*$", re.IGNORECASE),
    re.compile(r"^_{10,}\s*$"),
)
MAX_REPLY_CHARS = 4000


def is_bounce(sender: str, subject: str) -> bool:
    sender = (sender or "").lower()
    subject = (subject or "").lower()
    return any(s in sender for s in BOUNCE_SENDERS) or any(
        subject.startswith(word) or f": {word}" in subject[:40] for word in BOUNCE_SUBJECTS
    )


def new_text(text: str) -> str:
    """The student's own words: stops at the quoted earlier email, drops '>' lines."""
    lines = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if any(marker.match(stripped) for marker in QUOTE_MARKERS):
            break
        if stripped.startswith(">"):
            continue
        lines.append(line.rstrip())
    result = "\n".join(lines).strip()
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result[:MAX_REPLY_CHARS]
