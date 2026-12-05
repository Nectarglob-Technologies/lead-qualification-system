import json
from datetime import UTC, datetime

import pytest

from app.integrations.whatsapp.errors import WhatsAppPayloadError
from app.integrations.whatsapp.webhooks import parse_webhook_payload


def test_parse_text_interactive_and_status_events_from_batch():
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-123",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "phone-456"},
                            "contacts": [{"wa_id": "919876543210", "user_id": "business-user-1"}],
                            "messages": [
                                {
                                    "from": "919876543210",
                                    "from_user_id": "business-user-1",
                                    "id": "wamid.incoming-1",
                                    "timestamp": "1700000000",
                                    "type": "text",
                                    "text": {"body": "B.Com, 2020"},
                                },
                                {
                                    "from_user_id": "business-user-1",
                                    "id": "wamid.incoming-2",
                                    "timestamp": "1700000001",
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "button_reply",
                                        "button_reply": {"id": "emi_yes", "title": "EMI works"},
                                    },
                                },
                            ],
                            "statuses": [
                                {
                                    "id": "wamid.outgoing-1",
                                    "status": "delivered",
                                    "timestamp": "1700000002",
                                    "recipient_id": "919876543210",
                                },
                                {
                                    "id": "wamid.outgoing-2",
                                    "status": "failed",
                                    "timestamp": "1700000003",
                                    "errors": [{"code": 131026, "title": "Undeliverable"}],
                                },
                            ],
                        },
                    }
                ],
            }
        ],
    }

    batch = parse_webhook_payload(json.dumps(payload).encode())

    assert len(batch.messages) == 2
    assert batch.messages[0].business_account_id == "waba-123"
    assert batch.messages[0].phone_number_id == "phone-456"
    assert batch.messages[0].from_number == "919876543210"
    assert batch.messages[0].business_scoped_user_id == "business-user-1"
    assert batch.messages[0].text == "B.Com, 2020"
    assert batch.messages[0].timestamp == datetime.fromtimestamp(1700000000, tz=UTC)
    assert batch.messages[1].text == "EMI works"
    assert batch.messages[1].quick_reply_id == "emi_yes"
    assert len(batch.statuses) == 2
    assert batch.statuses[0].status == "delivered"
    assert batch.statuses[0].recipient_number == "919876543210"
    assert batch.statuses[1].business_scoped_user_id is None
    assert batch.statuses[1].error_codes == ("131026",)


def test_parser_supports_bsuid_when_phone_number_is_unavailable():
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-123",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "phone-456"},
                            "contacts": [{"user_id": "business-user-1"}],
                            "messages": [
                                {
                                    "from_user_id": "business-user-1",
                                    "id": "wamid.incoming-1",
                                    "timestamp": "1700000000",
                                    "type": "text",
                                    "text": {"body": "Hello"},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }

    message = parse_webhook_payload(payload).messages[0]

    assert message.from_number is None
    assert message.business_scoped_user_id == "business-user-1"


@pytest.mark.parametrize(
    "payload",
    [
        b"not-json",
        {"object": "page", "entry": []},
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "field": "messages",
                            "value": {"metadata": {}, "messages": [{"timestamp": "bad"}]},
                        }
                    ]
                }
            ],
        },
    ],
)
def test_invalid_payloads_fail_with_safe_validation_error(payload):
    with pytest.raises(WhatsAppPayloadError):
        parse_webhook_payload(payload)
