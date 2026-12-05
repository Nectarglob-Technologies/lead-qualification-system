"""WhatsApp Cloud API building blocks (Step 21A).

No webhook routes, database access, or conversation integration lives in this package yet.
"""

from app.integrations.whatsapp.cloud_api import CloudApiClient
from app.integrations.whatsapp.errors import WhatsAppError, WhatsAppPayloadError
from app.integrations.whatsapp.fake import FakeWhatsAppTransport
from app.integrations.whatsapp.security import (
    verify_webhook_signature,
    verify_webhook_token,
)
from app.integrations.whatsapp.webhooks import (
    IncomingMessage,
    MessageStatus,
    WebhookBatch,
    parse_webhook_payload,
)

__all__ = [
    "CloudApiClient",
    "FakeWhatsAppTransport",
    "IncomingMessage",
    "MessageStatus",
    "WhatsAppError",
    "WhatsAppPayloadError",
    "WebhookBatch",
    "parse_webhook_payload",
    "verify_webhook_signature",
    "verify_webhook_token",
]
