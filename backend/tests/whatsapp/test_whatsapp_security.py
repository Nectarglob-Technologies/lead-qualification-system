import hashlib
import hmac

import pytest

from app.integrations.whatsapp.security import verify_webhook_signature, verify_webhook_token

SECRET = "test-meta-app-secret"
BODY = b'{"object":"whatsapp_business_account","entry":[]}'


def signature(body=BODY, secret=SECRET):
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_valid_signature_matches_exact_raw_body():
    assert verify_webhook_signature(BODY, signature(), SECRET)
    assert not verify_webhook_signature(BODY + b" ", signature(), SECRET)


@pytest.mark.parametrize("header", [None, "", "sha1=abcd", "sha256=bad", "badsha256=" + "0" * 64])
def test_missing_or_malformed_signature_is_rejected(header):
    assert not verify_webhook_signature(BODY, header, SECRET)


def test_wrong_secret_and_empty_secret_are_rejected():
    assert not verify_webhook_signature(BODY, signature(), "wrong-secret")
    assert not verify_webhook_signature(BODY, signature(), "")


def test_webhook_verification_token_comparison():
    assert verify_webhook_token("local-test-token", "local-test-token")
    assert not verify_webhook_token("wrong-token", "local-test-token")
    assert not verify_webhook_token("local-test-token", "")
