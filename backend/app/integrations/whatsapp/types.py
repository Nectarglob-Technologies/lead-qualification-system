"""Transport-neutral types shared by the real and fake WhatsApp clients."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SendResult:
    """Meta's accepted message identifier and the normalized recipient number."""

    provider_message_id: str
    recipient: str
