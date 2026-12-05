"""Full login flow against your real database (everything is rolled back afterwards)."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pwdlib")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.api.routes import auth as auth_routes  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.tokens import create_access_token  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import AuditLog  # noqa: E402
from app.services.auth_service import GENERIC_LOGIN_ERROR  # noqa: E402

TEST_PASSWORD = "Blue-River-42!"  # same as tests/integration/conftest.py

pytestmark = pytest.mark.integration

LOGIN = "/api/v1/auth/login"


def login(client, email, password=TEST_PASSWORD):
    return client.post(LOGIN, json={"email": email, "password": password})


def bearer(response) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def audit_actions(db_session, user_id) -> list[str]:
    rows = db_session.scalars(
        select(AuditLog.action).where(AuditLog.entity_id == str(user_id)).order_by(AuditLog.id)
    )
    return list(rows)


def test_login_success_and_profile(api_client, make_staff, db_session):
    user = make_staff("manager")
    response = login(api_client, user.email.upper())  # email is case-insensitive
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert 0 < body["expires_in"] <= get_settings().access_token_minutes * 60
    assert body["user"]["role"] == "manager"
    assert "password_hash" not in response.text and TEST_PASSWORD not in response.text

    me = api_client.get("/api/v1/auth/me", headers=bearer(response))
    assert me.status_code == 200
    assert me.json()["email"] == user.email

    db_session.refresh(user.credential)
    assert user.credential.last_login_at is not None
    assert "login" in audit_actions(db_session, user.id)


def test_wrong_password_and_unknown_email_look_the_same(api_client, make_staff):
    user = make_staff()
    wrong = login(api_client, user.email, "Wrong-Password-1")
    unknown = login(api_client, f"nobody-{uuid.uuid4().hex[:6]}@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]
    assert wrong.json()["error"]["message"] == GENERIC_LOGIN_ERROR


def test_lockout_after_repeated_failures_and_unlock(api_client, make_staff, db_session):
    user = make_staff()
    attempts = get_settings().login_max_attempts
    for _ in range(attempts):
        assert login(api_client, user.email, "Wrong-Password-1").status_code == 401

    # Locked: even the correct password is refused, with a clear message
    locked = login(api_client, user.email)
    assert locked.status_code == 401
    assert "temporarily locked" in locked.json()["error"]["message"]
    # A wrong password while locked still gets the generic message (reveals nothing)
    assert login(api_client, user.email, "Wrong-Password-1").json()["error"]["message"] == (
        GENERIC_LOGIN_ERROR
    )
    assert "account_locked" in audit_actions(db_session, user.id)

    # After the lock time has passed, the correct password works again
    db_session.refresh(user.credential)
    user.credential.locked_until = datetime.now(UTC) - timedelta(minutes=1)
    db_session.flush()
    assert login(api_client, user.email).status_code == 200
    db_session.refresh(user.credential)
    assert user.credential.failed_attempts == 0 and user.credential.locked_until is None


def test_inactive_user_cannot_log_in_and_existing_token_stops(api_client, make_staff, db_session):
    user = make_staff()
    headers = bearer(login(api_client, user.email))
    user.is_active = False
    db_session.flush()
    assert api_client.get("/api/v1/auth/me", headers=headers).status_code == 401
    refused = login(api_client, user.email)
    assert refused.status_code == 401
    assert "inactive" in refused.json()["error"]["message"]


def test_logout_invalidates_all_tokens(api_client, make_staff):
    user = make_staff()
    first = bearer(login(api_client, user.email))
    second = bearer(login(api_client, user.email))
    assert api_client.post("/api/v1/auth/logout", headers=first).status_code == 204
    assert api_client.get("/api/v1/auth/me", headers=first).status_code == 401
    assert api_client.get("/api/v1/auth/me", headers=second).status_code == 401
    assert login(api_client, user.email).status_code == 200  # can log in again


def test_change_password(api_client, make_staff, db_session):
    user = make_staff()
    old = bearer(login(api_client, user.email))

    weak = api_client.post(
        "/api/v1/auth/change-password",
        headers=old,
        json={"current_password": TEST_PASSWORD, "new_password": "short"},
    )
    assert weak.status_code == 400
    assert weak.json()["error"]["details"]  # lists the broken rules

    wrong_current = api_client.post(
        "/api/v1/auth/change-password",
        headers=old,
        json={"current_password": "Not-The-Password-1", "new_password": "Green-Forest-77!"},
    )
    assert wrong_current.status_code == 400

    changed = api_client.post(
        "/api/v1/auth/change-password",
        headers=old,
        json={"current_password": TEST_PASSWORD, "new_password": "Green-Forest-77!"},
    )
    assert changed.status_code == 200
    assert api_client.get("/api/v1/auth/me", headers=old).status_code == 401  # old token dead
    assert api_client.get("/api/v1/auth/me", headers=bearer(changed)).status_code == 200
    assert login(api_client, user.email).status_code == 401  # old password dead
    assert login(api_client, user.email, "Green-Forest-77!").status_code == 200
    assert "password_change" in audit_actions(db_session, user.id)


def test_expired_token_is_refused(api_client, make_staff):
    user = make_staff()
    token, _ = create_access_token(
        user_id=user.id,
        role=user.role,
        token_version=user.credential.token_version,
        settings=get_settings(),
        now=datetime.now(UTC) - timedelta(hours=3),
    )
    response = api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert "expired" in response.json()["error"]["message"]


def test_form_login_used_by_docs(api_client, make_staff):
    user = make_staff()
    response = api_client.post(
        "/api/v1/auth/token", data={"username": user.email, "password": TEST_PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["access_token"]


def test_no_audit_entry_contains_the_password(api_client, make_staff, db_session):
    user = make_staff()
    login(api_client, user.email, "Wrong-Password-1")
    login(api_client, user.email)
    for entry in db_session.scalars(select(AuditLog).where(AuditLog.entity_id == str(user.id))):
        text = f"{entry.before} {entry.after}"
        assert TEST_PASSWORD not in text and "Wrong-Password-1" not in text


def test_login_rate_limit_with_memurai(db_session, make_staff, monkeypatch):
    """Real rate limit in Memurai: the 4th attempt within a minute is refused (limit 3 here)."""
    unique_address = f"test-{uuid.uuid4().hex}"
    monkeypatch.setattr(auth_routes, "client_address", lambda request: unique_address)
    settings = get_settings().model_copy(update={"login_rate_limit_per_minute": 3})
    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: db_session
    user = make_staff()
    # The limiter counts per clock minute: start in a fresh minute so all 4 attempts (about a
    # second each) fall in the same one. Otherwise the test fails now and then at random.
    if time.time() % 60 > 45:
        time.sleep(61 - time.time() % 60)
    with TestClient(app) as client:
        codes = [login(client, user.email, "Wrong-Password-1").status_code for _ in range(4)]
        assert codes[:3] == [401, 401, 401]
        assert codes[3] == 429
        blocked = login(client, user.email, "Wrong-Password-1")
        assert int(blocked.headers["Retry-After"]) > 0
