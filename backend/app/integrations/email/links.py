"""Signed email links and the lead's reference code (no database, no network).

A link token is  <payload>.<signature>:  the payload (base64url JSON) holds only the
touchpoint id, the link kind (c = click, o = open, u = unsubscribe) and, for clicks, the
index of the link in that email. The target address is read from the saved email, never from
the link, so a link can't be changed to send people elsewhere (no open redirect).
The signature is HMAC-SHA256 with EMAIL_LINK_SECRET. Keep that secret unchanged: links in
emails already sent stop working if it changes.

The reference code (6 letters/digits) is derived from the lead id with the same secret. It
is printed in the subject ("[Yangpoo #K7Q2X9] ...") and in the WhatsApp message the button
prepares ("... (ref K7Q2X9)"), so replies and chats can be matched to the lead.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from urllib.parse import quote

KINDS = {"c": "click", "o": "open", "u": "unsubscribe"}
REF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: easy to read and type
REF_LENGTH = 6
_REF_IN_TEXT = re.compile(rf"\bref[\s:#-]*([{REF_ALPHABET}]{{{REF_LENGTH}}})\b", re.IGNORECASE)


@dataclass(frozen=True)
class LinkData:
    touchpoint_id: int
    kind: str  # click | open | unsubscribe
    index: int = 0


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _signature(secret: str, payload: str) -> str:
    digest = hmac.new(secret.encode(), b"email-link:" + payload.encode(), hashlib.sha256)
    return _b64(digest.digest()[:16])


def make_token(secret: str, touchpoint_id: int, kind: str, index: int = 0) -> str:
    short = {v: k for k, v in KINDS.items()}[kind]
    body = {"t": touchpoint_id, "k": short}
    if kind == "click":
        body["i"] = index
    payload = _b64(json.dumps(body, separators=(",", ":")).encode())
    return f"{payload}.{_signature(secret, payload)}"


def read_token(secret: str, token: str) -> LinkData | None:
    """The link's data, or None when the token was changed, damaged or never ours."""
    if not secret or not token or token.count(".") != 1:
        return None
    payload, signature = token.split(".")
    if not hmac.compare_digest(_signature(secret, payload), signature):
        return None
    try:
        body = json.loads(_unb64(payload))
        return LinkData(int(body["t"]), KINDS[body["k"]], int(body.get("i", 0)))
    except (ValueError, KeyError, TypeError):
        return None


def ref_code(secret: str, lead_id) -> str:
    digest = hmac.new(secret.encode(), b"lead-ref:" + str(lead_id).encode(), hashlib.sha256)
    number = int.from_bytes(digest.digest()[:8], "big")
    chars = []
    for _ in range(REF_LENGTH):
        number, rest = divmod(number, len(REF_ALPHABET))
        chars.append(REF_ALPHABET[rest])
    return "".join(chars)


def ref_in_text(text: str | None) -> str | None:
    """'Hi, I'm interested (ref K7Q2X9)' -> 'K7Q2X9'; also '#K7Q2X9' in a subject tag."""
    if not text:
        return None
    match = _REF_IN_TEXT.search(text)
    return match.group(1).upper() if match else None


def ref_in_subject(subject: str | None, tag: str) -> str | None:
    """'RE: [Yangpoo #K7Q2X9] Your enquiry' -> 'K7Q2X9'."""
    if not subject:
        return None
    pattern = rf"\[{re.escape(tag)}\s*#([{REF_ALPHABET}]{{{REF_LENGTH}}})\]"
    match = re.search(pattern, subject, re.IGNORECASE)
    return match.group(1).upper() if match else None


def whatsapp_link(display_number: str, ref: str) -> str:
    digits = "".join(c for c in display_number if c.isdigit())
    text = f"Hi, I'm interested (ref {ref})"
    return f"https://wa.me/{digits}?text={quote(text)}"


def url(base: str, kind: str, token: str) -> str:
    path = {"click": "c", "open": "o", "unsubscribe": "u"}[kind]
    return f"{base.rstrip('/')}/e/{path}/{token}"
