"""Parse WhatsApp Cloud API webhook batches into small normalized records.

These helpers perform no database writes and retain no unfiltered Meta payload. Callers must
verify the request signature before parsing its body.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.integrations.whatsapp.errors import WhatsAppPayloadError


@dataclass(frozen=True)
class IncomingMessage:
    business_account_id: str
    phone_number_id: str
    provider_message_id: str
    from_number: str | None
    business_scoped_user_id: str | None
    timestamp: datetime
    message_type: str
    text: str | None
    quick_reply_id: str | None = None


@dataclass(frozen=True)
class MessageStatus:
    business_account_id: str
    phone_number_id: str
    provider_message_id: str
    recipient_number: str | None
    business_scoped_user_id: str | None
    status: str
    timestamp: datetime
    error_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class WebhookBatch:
    messages: tuple[IncomingMessage, ...] = ()
    statuses: tuple[MessageStatus, ...] = ()


def _record(value: Any, location: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise WhatsAppPayloadError(f"Invalid WhatsApp webhook: {location} must be an object")
    return value


def _list(value: Any, location: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise WhatsAppPayloadError(f"Invalid WhatsApp webhook: {location} must be a list")
    return value


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _timestamp(value: Any, location: str) -> datetime:
    try:
        stamp = int(value)
        return datetime.fromtimestamp(stamp, tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise WhatsAppPayloadError(
            f"Invalid WhatsApp webhook: {location} must be a Unix timestamp"
        ) from exc


def _message_content(message: Mapping[str, Any]) -> tuple[str | None, str | None]:
    kind = str(message.get("type") or "unknown")
    if kind == "text":
        item = message.get("text")
        return (_text(item.get("body")) if isinstance(item, Mapping) else None, None)
    if kind == "button":
        item = message.get("button")
        if isinstance(item, Mapping):
            return _text(item.get("text")), _text(item.get("payload"))
    if kind == "interactive":
        item = message.get("interactive")
        if isinstance(item, Mapping):
            for key in ("button_reply", "list_reply"):
                reply = item.get(key)
                if isinstance(reply, Mapping):
                    return _text(reply.get("title")) or _text(reply.get("id")), _text(
                        reply.get("id")
                    )
    return None, None


def parse_webhook_payload(payload: bytes | bytearray | Mapping[str, Any]) -> WebhookBatch:
    """Parse all incoming messages and status updates in a Meta webhook batch."""
    if isinstance(payload, (bytes, bytearray)):
        try:
            decoded = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WhatsAppPayloadError("Invalid WhatsApp webhook: body is not valid JSON") from exc
    else:
        decoded = payload

    root = _record(decoded, "body")
    if root.get("object") != "whatsapp_business_account":
        raise WhatsAppPayloadError("Invalid WhatsApp webhook: unexpected object type")

    messages: list[IncomingMessage] = []
    statuses: list[MessageStatus] = []
    for entry_index, entry_value in enumerate(_list(root.get("entry"), "entry")):
        entry = _record(entry_value, f"entry[{entry_index}]")
        account_id = _text(entry.get("id")) or ""
        for change_index, change_value in enumerate(
            _list(entry.get("changes"), f"entry[{entry_index}].changes")
        ):
            change = _record(change_value, f"entry[{entry_index}].changes[{change_index}]")
            if change.get("field") != "messages":
                continue
            value = _record(change.get("value"), "messages change value")
            metadata = _record(value.get("metadata"), "metadata")
            phone_number_id = _text(metadata.get("phone_number_id")) or ""

            contact_numbers: dict[str, str] = {}
            contact_users: dict[str, str] = {}
            for contact_value in _list(value.get("contacts"), "contacts"):
                contact = _record(contact_value, "contact")
                number = _text(contact.get("wa_id"))
                user_id = _text(contact.get("user_id"))
                if number and user_id:
                    contact_numbers[number] = user_id
                if user_id and number:
                    contact_users[user_id] = number

            for message_value in _list(value.get("messages"), "messages"):
                message = _record(message_value, "message")
                external_id = _text(message.get("id"))
                if not external_id:
                    raise WhatsAppPayloadError("Invalid WhatsApp webhook: message id is missing")
                from_number = _text(message.get("from"))
                user_id = _text(message.get("from_user_id"))
                if not from_number and user_id:
                    from_number = contact_users.get(user_id)
                if not user_id and from_number:
                    user_id = contact_numbers.get(from_number)
                content, quick_reply_id = _message_content(message)
                messages.append(
                    IncomingMessage(
                        business_account_id=account_id,
                        phone_number_id=phone_number_id,
                        provider_message_id=external_id,
                        from_number=from_number,
                        business_scoped_user_id=user_id,
                        timestamp=_timestamp(message.get("timestamp"), "message timestamp"),
                        message_type=str(message.get("type") or "unknown"),
                        text=content,
                        quick_reply_id=quick_reply_id,
                    )
                )

            for status_value in _list(value.get("statuses"), "statuses"):
                item = _record(status_value, "status")
                external_id = _text(item.get("id"))
                if not external_id:
                    raise WhatsAppPayloadError("Invalid WhatsApp webhook: status id is missing")
                recipient = _text(item.get("recipient_id"))
                user_id = _text(item.get("recipient_user_id"))
                if not recipient and user_id:
                    recipient = contact_users.get(user_id)
                if not user_id and recipient:
                    user_id = contact_numbers.get(recipient)
                error_codes = tuple(
                    str(error.get("code"))
                    for error in _list(item.get("errors"), "status errors")
                    if isinstance(error, Mapping) and error.get("code") is not None
                )
                statuses.append(
                    MessageStatus(
                        business_account_id=account_id,
                        phone_number_id=phone_number_id,
                        provider_message_id=external_id,
                        recipient_number=recipient,
                        business_scoped_user_id=user_id,
                        status=str(item.get("status") or "unknown"),
                        timestamp=_timestamp(item.get("timestamp"), "status timestamp"),
                        error_codes=error_codes,
                    )
                )

    return WebhookBatch(messages=tuple(messages), statuses=tuple(statuses))
