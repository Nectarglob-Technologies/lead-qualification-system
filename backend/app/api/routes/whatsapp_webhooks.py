"""Unauthenticated Meta webhook boundary; authenticity is established with Meta's HMAC."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import SessionDep
from app.core.config import Settings
from app.integrations.whatsapp.errors import WhatsAppPayloadError
from app.integrations.whatsapp.security import verify_webhook_signature, verify_webhook_token
from app.integrations.whatsapp.webhooks import parse_webhook_payload
from app.models import WhatsAppWebhookEvent

logger = logging.getLogger("app.whatsapp")
router = APIRouter(prefix="/webhooks/whatsapp", tags=["WhatsApp webhooks"])
MAX_BODY_BYTES = 1_000_000


def _settings(request: Request) -> Settings:
    return request.app.state.settings


@router.get("", response_class=PlainTextResponse, include_in_schema=True)
def verify(request: Request):
    settings = _settings(request)
    query = request.query_params
    if query.get("hub.mode") != "subscribe" or not verify_webhook_token(
        query.get("hub.verify_token"), settings.whatsapp_verify_token
    ):
        return PlainTextResponse("Forbidden", status_code=403)
    return PlainTextResponse(query.get("hub.challenge", ""))


@router.post("")
async def receive(request: Request, session: SessionDep):
    settings = _settings(request)
    if not settings.whatsapp_enabled or settings.whatsapp_config_problems():
        return Response(status_code=503)
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        return Response(status_code=413)
    if not verify_webhook_signature(
        body, request.headers.get("X-Hub-Signature-256"), settings.whatsapp_app_secret
    ):
        return Response(status_code=401)
    try:
        batch = parse_webhook_payload(body)
    except WhatsAppPayloadError:
        return Response(status_code=400)

    rows = []
    ignored = 0

    def ours(item) -> bool:
        # Another account or number (e.g. a second number on the same Meta app): skipped, not
        # rejected. Rejecting the batch would make Meta resend it, holding up the good events.
        return (
            item.business_account_id == settings.whatsapp_business_account_id
            and item.phone_number_id == settings.whatsapp_phone_number_id
        )

    for item in batch.messages:
        if not ours(item):
            ignored += 1
            continue
        rows.append(
            {
                "business_account_id": item.business_account_id,
                "phone_number_id": item.phone_number_id,
                "event_key": f"in:{item.provider_message_id}",
                "event_type": "incoming_message",
                "provider_message_id": item.provider_message_id,
                "whatsapp_user_id": item.business_scoped_user_id,
                "payload": {
                    "from_number": item.from_number,
                    "timestamp": item.timestamp.isoformat(),
                    "message_type": item.message_type,
                    "text": item.text,
                    "quick_reply_id": item.quick_reply_id,
                },
            }
        )
    for item in batch.statuses:
        if not ours(item):
            ignored += 1
            continue
        rows.append(
            {
                "business_account_id": item.business_account_id,
                "phone_number_id": item.phone_number_id,
                "event_key": (
                    f"status:{item.provider_message_id}:{item.status}:"
                    f"{int(item.timestamp.timestamp())}"
                ),
                "event_type": "message_status",
                "provider_message_id": item.provider_message_id,
                "whatsapp_user_id": item.business_scoped_user_id,
                "payload": {
                    "status": item.status,
                    "timestamp": item.timestamp.isoformat(),
                    "recipient_number": item.recipient_number,
                    "error_codes": list(item.error_codes),
                },
            }
        )
    if rows:
        session.execute(
            insert(WhatsAppWebhookEvent)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_whatsapp_webhook_event_account_key")
        )
        session.commit()
    if ignored:
        logger.warning(
            "WhatsApp webhook: ignored %s item(s) for another account or number", ignored
        )
    return {"received": len(rows), "ignored": ignored}
