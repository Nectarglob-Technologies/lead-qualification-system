"""In-memory Outlook mailbox for tests and offline development; it never uses a network.

sent        emails "sent" (to, subject, html)
outcomes    each draft / send call takes the first item; an exception is raised instead
            (None = work normally), to test timeouts and crashes
folders     folder name -> id; inbox     messages of the read folder (Graph-shaped dicts)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.integrations.email.graph import Draft


@dataclass
class FakeSent:
    to: str
    subject: str
    html: str
    draft_id: str


@dataclass
class FakeMailClient:
    sent: list[FakeSent] = field(default_factory=list)
    drafts: dict[str, dict[str, Any]] = field(default_factory=dict)
    outcomes: list[Exception | None] = field(default_factory=list)
    folders: dict[str, str] = field(default_factory=lambda: {"LQA": "folder-lqa"})
    inbox: list[dict[str, Any]] = field(default_factory=list)
    texts: dict[str, str] = field(default_factory=dict)
    read_folders: list[str] = field(default_factory=list)

    def _maybe_fail(self) -> None:
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if outcome is not None:
                raise outcome

    def create_draft(self, to: str, subject: str, html: str) -> Draft:
        self._maybe_fail()
        number = len(self.drafts) + 1
        draft = Draft(
            id=f"draft-{number}",
            internet_message_id=f"<fake-{number}@lqa.test>",
            conversation_id=f"conv-{number}",
        )
        self.drafts[draft.id] = {"to": to, "subject": subject, "html": html}
        return draft

    def send_draft(self, draft_id: str, to: str) -> None:
        self._maybe_fail()
        draft = self.drafts[draft_id]
        self.sent.append(FakeSent(to, draft["subject"], draft["html"], draft_id))

    def find_folder(self, name: str) -> str:
        from app.integrations.email.errors import EmailError

        for folder, folder_id in self.folders.items():
            if folder.lower() == name.lower():
                return folder_id
        raise EmailError("config", f"No folder called {name!r} in the mailbox")

    def delta(self, folder_id: str, delta_link: str | None):
        self.read_folders.append(folder_id)
        start = int((delta_link or "fake-delta:0").split(":")[1])
        return list(self.inbox[start:]), f"fake-delta:{len(self.inbox)}"

    def message_text(self, message_id: str) -> str:
        return self.texts.get(message_id, "")

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        pass
