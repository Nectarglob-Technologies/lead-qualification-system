"""Microsoft Graph mail client: create a draft, send it, and read ONE folder.

Sending is two calls: create the draft (gives the message ids, so replies and bounces can be
matched later) and send it. Only the send can deliver an email; a failure while creating
the draft means nothing was sent.

Reading is limited to the folder named in EMAIL_READ_FOLDER (default "LQA"), found among the
top-level folders or directly under the Inbox. No other folder is ever listed or read, and
nothing in the mailbox is moved, marked read or deleted.

Outbound calls need EMAIL_ENABLED and EMAIL_LIVE_SEND_ENABLED; outside production, and in
production while EMAIL_RECIPIENTS=test, they reach only EMAIL_TEST_RECIPIENTS. Inject an
``httpx.BaseTransport`` (and a token provider) in tests so calls never reach Microsoft.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import Settings
from app.integrations.email.errors import EmailError

GRAPH = "https://graph.microsoft.com/v1.0"
_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MESSAGE_FIELDS = "subject,from,receivedDateTime,conversationId,internetMessageId,bodyPreview"


@dataclass(frozen=True)
class Draft:
    id: str
    internet_message_id: str | None
    conversation_id: str | None


@dataclass(frozen=True)
class MailItem:
    """One message of the read folder (only what matching needs; no full body)."""

    id: str
    subject: str
    sender: str
    sender_name: str
    received_at: str | None
    conversation_id: str | None
    internet_message_id: str | None
    preview: str


def item_from_graph(data: dict[str, Any]) -> MailItem:
    sender = ((data.get("from") or {}).get("emailAddress")) or {}
    return MailItem(
        id=str(data.get("id") or ""),
        subject=str(data.get("subject") or ""),
        sender=str(sender.get("address") or "").lower(),
        sender_name=str(sender.get("name") or ""),
        received_at=data.get("receivedDateTime"),
        conversation_id=data.get("conversationId"),
        internet_message_id=data.get("internetMessageId"),
        preview=str(data.get("bodyPreview") or ""),
    )


class GraphMailClient:
    def __init__(
        self,
        settings: Settings,
        token_provider,
        *,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings
        self._tokens = token_provider
        self._owns_client = client is None
        self._client = client or httpx.Client(
            transport=transport, timeout=settings.email_timeout_seconds
        )
        self._mailbox = quote(settings.email_mailbox.strip(), safe="@.")

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> GraphMailClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ----------------------------------------------------------------- sending
    def create_draft(self, to: str, subject: str, html: str) -> Draft:
        self._require_live_send(to)
        body = {
            "subject": subject,
            "body": {"contentType": "HTML", "content": html},
            "toRecipients": [{"emailAddress": {"address": to.strip()}}],
        }
        try:
            data = self._call("POST", f"/users/{self._mailbox}/messages", json=body)
        except EmailError as error:
            # Nothing can have been sent: only a draft was being created.
            raise EmailError(
                "draft_failed", f"Draft not created: {error}", status=error.status
            ) from error
        if not isinstance(data, dict) or not data.get("id"):
            raise EmailError("draft_failed", "Microsoft did not return the draft's id")
        return Draft(
            id=str(data["id"]),
            internet_message_id=data.get("internetMessageId"),
            conversation_id=data.get("conversationId"),
        )

    def send_draft(self, draft_id: str, to: str) -> None:
        self._require_live_send(to)
        self._call("POST", f"/users/{self._mailbox}/messages/{quote(draft_id, safe='')}/send")

    # ----------------------------------------------------------------- reading
    def find_folder(self, name: str) -> str:
        """The id of the folder called `name` (top level, or directly under the Inbox)."""
        self._require_enabled()
        wanted = name.strip().replace("'", "''")
        condition = quote("displayName eq '" + wanted + "'")
        query = f"?$filter={condition}&$select=id,displayName"
        for path in (
            f"/users/{self._mailbox}/mailFolders{query}",
            f"/users/{self._mailbox}/mailFolders/inbox/childFolders{query}",
        ):
            data = self._call("GET", path)
            for folder in (data or {}).get("value", []):
                if str(folder.get("displayName", "")).lower() == name.strip().lower():
                    return str(folder["id"])
        raise EmailError(
            "config",
            f"No folder called {name!r} in the mailbox: create it in Outlook (top level or "
            "under Inbox) and add a rule that moves replies there",
        )

    def delta(self, folder_id: str, delta_link: str | None) -> tuple[list[dict], str | None]:
        """New / changed messages of the folder since delta_link (None = from the start)."""
        self._require_enabled()
        fresh = (
            f"{GRAPH}/users/{self._mailbox}/mailFolders/{quote(folder_id, safe='')}"
            f"/messages/delta?$select={MESSAGE_FIELDS}"
        )
        url = delta_link or fresh
        restarted = False
        items: list[dict] = []
        new_link = None
        for _page in range(50):  # at most 50 pages per check
            try:
                data = self._call("GET", url, absolute=True) or {}
            except EmailError as error:
                # Graph forgot the saved position (410 Gone: too old, e.g. after a restore or a
                # long pause). Read the folder again from the start; messages already handled
                # are recognised by their id and skipped.
                if error.status == 410 and delta_link and url == delta_link and not restarted:
                    restarted = True
                    url = fresh
                    continue
                raise
            items.extend(data.get("value", []))
            if data.get("@odata.nextLink"):
                url = data["@odata.nextLink"]
                continue
            new_link = data.get("@odata.deltaLink")
            break
        if new_link is None:
            new_link = url  # more pages left: continue from here next time
        return items, new_link

    def message_text(self, message_id: str) -> str:
        """The new text of one message (Outlook's uniqueBody, without the quoted email)."""
        self._require_enabled()
        data = self._call(
            "GET",
            f"/users/{self._mailbox}/messages/{quote(message_id, safe='')}?$select=uniqueBody,body",
            headers={"Prefer": 'outlook.body-content-type="text"'},
        )
        unique = ((data or {}).get("uniqueBody") or {}).get("content")
        full = ((data or {}).get("body") or {}).get("content")
        return str(unique or full or "")

    # ----------------------------------------------------------------- plumbing
    def _require_enabled(self) -> None:
        if not self.settings.email_enabled:
            raise EmailError("disabled", "Email is disabled (EMAIL_ENABLED=false)")
        if self.settings.email_config_problems():
            raise EmailError("config", "Email configuration is incomplete")

    def _require_live_send(self, to: str) -> None:
        self._require_enabled()
        if not self.settings.email_live_send_enabled:
            raise EmailError("disabled", "Live email sending is disabled")
        address = (to or "").strip().lower()
        if not _ADDRESS.fullmatch(address):
            raise EmailError("bad_request", "The recipient is not a valid email address")
        if self.settings.email_test_only and address not in (
            self.settings.email_test_recipient_list
        ):
            raise EmailError(
                "not_allowed",
                "Emails go only to EMAIL_TEST_RECIPIENTS (outside production, or while "
                "EMAIL_RECIPIENTS=test)",
            )

    def _call(self, method: str, path: str, *, json=None, headers=None, absolute=False):
        url = path if absolute else GRAPH + path
        if not url.startswith(GRAPH + "/"):
            raise EmailError("bad_request", "Only Microsoft Graph addresses are called")
        token = self._tokens.get_token()
        request_headers = {"Authorization": f"Bearer {token}", **(headers or {})}
        if json is not None:
            request_headers["Content-Type"] = "application/json"
        try:
            response = self._client.request(method, url, headers=request_headers, json=json)
        except httpx.TimeoutException as error:
            raise EmailError(
                "timeout", "Microsoft Graph timed out; the result is unknown", retryable=True
            ) from error
        except httpx.RequestError as error:
            raise EmailError(
                "unavailable", "Microsoft Graph could not be reached", retryable=True
            ) from error
        if response.status_code in (401, 403):
            raise EmailError(
                "forbidden",
                f"Microsoft Graph refused access (HTTP {response.status_code}): check the "
                "Exchange RBAC role assignments for this app and EMAIL_MAILBOX",
                status=response.status_code,
            )
        if response.is_error:
            raise EmailError(
                "provider_error",
                f"Microsoft Graph returned HTTP {response.status_code}",
                status=response.status_code,
                retryable=response.status_code == 429 or response.status_code >= 500,
            )
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            return None
