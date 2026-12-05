"""In-memory WhatsApp transport for tests and offline development; it never uses a network."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from app.integrations.whatsapp.types import SendResult


@dataclass(frozen=True)
class FakeSentMessage:
    recipient: str
    message_type: str
    text: str | None = None
    template_name: str | None = None
    language: str | None = None
    components: tuple[dict[str, Any], ...] = ()
    interactive: dict[str, Any] | None = None


@dataclass
class FakeWhatsAppTransport:
    """Record sends in memory and return unique fake provider IDs."""

    sent: list[FakeSentMessage] = field(default_factory=list)
    # Tests: each send takes the first item; an exception is raised instead of sending
    # (None = send normally). Lets tests check timeouts, 429s and crashes without a network.
    outcomes: list[Exception | None] = field(default_factory=list)
    id_prefix: str = field(default_factory=lambda: uuid4().hex)

    def _maybe_fail(self) -> None:
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if outcome is not None:
                raise outcome

    def send_text(self, recipient: str, text: str) -> SendResult:
        self._maybe_fail()
        self.sent.append(FakeSentMessage(recipient=recipient, message_type="text", text=text))
        return SendResult(
            provider_message_id=f"wamid.fake.{self.id_prefix}.{len(self.sent):06d}",
            recipient=recipient,
        )

    def send_interactive(self, recipient: str, interactive: Mapping[str, Any]) -> SendResult:
        self._maybe_fail()
        self.sent.append(
            FakeSentMessage(
                recipient=recipient,
                message_type="interactive",
                text=(interactive.get("body") or {}).get("text"),
                interactive=deepcopy(dict(interactive)),
            )
        )
        return SendResult(
            provider_message_id=f"wamid.fake.{self.id_prefix}.{len(self.sent):06d}",
            recipient=recipient,
        )

    def send_template(
        self,
        recipient: str,
        template_name: str,
        language: str,
        *,
        components: Sequence[Mapping[str, Any]] = (),
    ) -> SendResult:
        self._maybe_fail()
        self.sent.append(
            FakeSentMessage(
                recipient=recipient,
                message_type="template",
                template_name=template_name,
                language=language,
                components=tuple(deepcopy(dict(component)) for component in components),
            )
        )
        return SendResult(
            provider_message_id=f"wamid.fake.{self.id_prefix}.{len(self.sent):06d}",
            recipient=recipient,
        )
