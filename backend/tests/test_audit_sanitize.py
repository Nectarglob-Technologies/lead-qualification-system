"""Audit entries never contain secrets and are always JSON-safe."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from app.core.logging import MASK
from app.services.audit import sanitize_for_audit


def test_secrets_are_masked():
    data = {"email": "a@b.com", "password": "x", "password_hash": "$argon2...", "token": "t"}
    assert sanitize_for_audit(data) == {
        "email": "a@b.com",
        "password": MASK,
        "password_hash": MASK,
        "token": MASK,
    }


def test_values_become_json_safe():
    uid = uuid.uuid4()
    when = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    out = sanitize_for_audit({"id": uid, "at": when, "weight": Decimal("0.35"), "n": 3})
    assert out == {"id": str(uid), "at": str(when), "weight": "0.35", "n": 3}


def test_none_stays_none():
    assert sanitize_for_audit(None) is None
