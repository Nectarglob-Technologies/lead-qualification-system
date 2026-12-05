"""Meta challenge verification is public and uses only the dedicated webhook token."""

from fastapi.testclient import TestClient


def test_meta_challenge_verification_succeeds_without_staff_login(build_app):
    app = build_app(
        whatsapp_verify_token="unit-test-meta-token",
        whatsapp_app_secret="unit-test-app-secret",
        whatsapp_enabled=True,
    )
    with TestClient(app) as client:
        response = client.get(
            "/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "unit-test-meta-token",
                "hub.challenge": "challenge-123",
            },
        )
    assert response.status_code == 200
    assert response.text == "challenge-123"


def test_meta_challenge_verification_rejects_wrong_token(build_app):
    app = build_app(whatsapp_verify_token="unit-test-meta-token")
    with TestClient(app) as client:
        response = client.get(
            "/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong-token",
                "hub.challenge": "challenge-123",
            },
        )
    assert response.status_code == 403


def test_items_for_another_account_are_ignored_not_rejected(build_app):
    """A batch with only foreign items: 200 with ignored=1 (Meta would resend a 400)."""
    import hashlib
    import hmac
    import json

    app = build_app(
        whatsapp_enabled=True,
        whatsapp_verify_token="unit-test-meta-token",
        whatsapp_app_secret="unit-test-app-secret",
        whatsapp_business_account_id="our-waba",
        whatsapp_phone_number_id="our-phone",
    )
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "someone-elses-waba",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "other-phone"},
                            "messages": [
                                {
                                    "from": "919876543210",
                                    "id": "wamid-foreign",
                                    "timestamp": "1770000000",
                                    "type": "text",
                                    "text": {"body": "not ours"},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
    body = json.dumps(payload).encode()
    digest = hmac.new(b"unit-test-app-secret", body, hashlib.sha256).hexdigest()
    with TestClient(app) as client:
        response = client.post(
            "/webhooks/whatsapp",
            content=body,
            headers={"Content-Type": "application/json", "X-Hub-Signature-256": f"sha256={digest}"},
        )
    assert response.status_code == 200
    assert response.json() == {"received": 0, "ignored": 1}
