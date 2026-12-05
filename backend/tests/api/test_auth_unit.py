"""Login protection without a database: tokens, role checks, rate limit, startup secret check."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.core import rate_limit
from app.core.config import Settings
from app.core.rate_limit import RateLimitResult
from app.core.tokens import create_access_token
from app.main import create_app


def make_settings(**overrides) -> Settings:
    values = {"app_env": "test", "jwt_secret_key": "api-unit-test-secret-key-0123456789-abcdef"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def fake_user(role: str):
    return SimpleNamespace(id=uuid.uuid4(), role=role, is_active=True)


def assert_401(response) -> dict:
    assert response.status_code == 401, response.text
    assert response.headers.get("WWW-Authenticate") == "Bearer"
    error = response.json()["error"]
    assert error["code"] == "unauthorized"
    assert error["request_id"] == response.headers["X-Request-ID"]
    return error


def test_missing_token_is_401(client):
    error = assert_401(client.get("/_test/any-user"))
    assert error["message"] == "Please log in."


def test_garbage_token_is_401(client):
    error = assert_401(client.get("/_test/any-user", headers={"Authorization": "Bearer abc.def"}))
    assert "not valid" in error["message"]


def test_token_signed_with_another_key_is_401(client):
    other = make_settings(jwt_secret_key="a-completely-different-secret-0123456789")
    token, _ = create_access_token(
        user_id=uuid.uuid4(), role="admin", token_version=0, settings=other
    )
    assert_401(client.get("/_test/any-user", headers={"Authorization": f"Bearer {token}"}))


def test_programmes_need_login(client):
    assert_401(client.get("/api/v1/programmes"))
    assert_401(client.get("/api/v1/programmes/NVU-OMBA"))


def test_health_stays_open(client):
    assert client.get("/health/live").status_code == 200


@pytest.mark.parametrize(
    ("role", "path", "status"),
    [
        ("admin", "/_test/admin-only", 200),
        ("manager", "/_test/admin-only", 403),
        ("counsellor", "/_test/admin-only", 403),
        ("admin", "/_test/managers", 200),
        ("manager", "/_test/managers", 200),
        ("counsellor", "/_test/managers", 403),
        ("counsellor", "/_test/any-user", 200),
    ],
)
def test_role_checks(build_app, role, path, status):
    app = build_app()
    app.dependency_overrides[get_current_user] = lambda: fake_user(role)
    with TestClient(app) as c:
        response = c.get(path)
    assert response.status_code == status
    if status == 403:
        assert response.json()["error"]["code"] == "forbidden"


def test_login_rate_limit_returns_429_with_retry_after(client, monkeypatch):
    monkeypatch.setattr(
        rate_limit, "hit", lambda *a, **k: RateLimitResult(False, 11, 10, retry_after=42)
    )
    response = client.post("/api/v1/auth/login", json={"email": "a@b.com", "password": "x"})
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "42"
    assert response.json()["error"]["code"] == "too_many_requests"


def test_login_input_is_validated(client):
    response = client.post("/api/v1/auth/login", json={"email": "", "password": ""})
    assert response.status_code == 422


def test_docs_show_authorize_button(build_app):
    with TestClient(build_app(app_env="development")) as c:
        spec = c.get("/openapi.json").json()
    schemes = spec["components"]["securitySchemes"]
    assert any(s.get("type") == "oauth2" for s in schemes.values())
    assert "/api/v1/auth/login" in spec["paths"]


@pytest.mark.parametrize("secret", ["", "too-short"])
def test_app_refuses_to_start_without_strong_secret(secret):
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        create_app(make_settings(jwt_secret_key=secret))
