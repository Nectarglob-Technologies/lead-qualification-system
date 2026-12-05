"""Email template -> subject, HTML and plain text (no database, no network).

Template variables: {{first_name}}, {{programme}}, {{chat_link}}. The body is plain text;
blank lines start a new paragraph. {{chat_link}} on its own line becomes the
"Chat on WhatsApp" button; without it the button is added after the body. Every email ends
with a short footer and an unsubscribe link. All student data is HTML-escaped.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

VARIABLES = ("first_name", "programme", "chat_link")
BUTTON_TEXT = "Chat on WhatsApp"
_VAR = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


@dataclass(frozen=True)
class Rendered:
    subject: str
    html: str
    text: str  # what the communication history shows (with the real chat link)


def unknown_variables(*texts: str | None) -> list[str]:
    found = {m.group(1) for t in texts if t for m in _VAR.finditer(t)}
    return sorted(found - set(VARIABLES))


def _fill(text: str, values: dict[str, str]) -> str:
    return _VAR.sub(lambda m: values.get(m.group(1), m.group(0)), text)


def _button(href: str) -> str:
    return (
        f'<p><a href="{html.escape(href, quote=True)}" style="display:inline-block;'
        "padding:10px 18px;background:#1f8f4e;color:#ffffff;text-decoration:none;"
        f'border-radius:6px;font-weight:bold">{BUTTON_TEXT}</a></p>'
    )


def render(
    *,
    subject: str,
    body: str,
    tag: str,
    ref: str,
    first_name: str,
    programme: str,
    chat_href: str,
    chat_target: str,
    unsubscribe_href: str,
    open_href: str | None,
    sender_name: str,
) -> Rendered:
    values = {"first_name": first_name, "programme": programme}
    subject_text = f"[{tag} #{ref}] " + " ".join(_fill(subject, values).split())

    paragraphs_html: list[str] = []
    text_lines: list[str] = []
    button_placed = False
    for block in re.split(r"\n\s*\n", body.strip()):
        if _VAR.fullmatch(block.strip() or "x") and "chat_link" in block:
            paragraphs_html.append(_button(chat_href))
            text_lines.append(f"{BUTTON_TEXT}: {chat_target}")
            button_placed = True
            continue
        filled = _fill(block, {**values, "chat_link": "\0"})
        escaped = html.escape(filled).replace("\0", html.escape(chat_href))
        paragraphs_html.append("<p>" + escaped.replace("\n", "<br>") + "</p>")
        text_lines.append(filled.replace("\0", chat_target))
    if not button_placed:
        paragraphs_html.append(_button(chat_href))
        text_lines.append(f"{BUTTON_TEXT}: {chat_target}")

    footer = (
        '<p style="font-size:12px;color:#777777">You are receiving this because of your '
        f"enquiry with {html.escape(sender_name)}. "
        f'<a href="{html.escape(unsubscribe_href, quote=True)}" style="color:#777777">'
        "Unsubscribe</a></p>"
    )
    pixel = (
        f'<img src="{html.escape(open_href, quote=True)}" width="1" height="1" alt="" '
        'style="display:block;border:0">'
        if open_href
        else ""
    )
    page = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;'
        f'color:#222222">{"".join(paragraphs_html)}{footer}{pixel}</div>'
    )
    return Rendered(subject_text, page, "\n\n".join(text_lines))
