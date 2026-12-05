"""Admin AI endpoints: who may use them, production switch-off, and the answers."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from tests.ai.helpers import FakeStatusError, MemoryRedis, ScriptedChat

from app.ai.cost import DailyBudget
from app.ai.gateway import AIGateway
from app.api.deps import get_ai_gateway, get_current_user


def fake_user(role: str):
    return SimpleNamespace(id=uuid.uuid4(), role=role, is_active=True)


def offline_gateway(app, **kwargs) -> AIGateway:
    budget = DailyBudget(None, client=MemoryRedis())
    return AIGateway(app.state.settings, budget=budget, sleep=lambda s: None, **kwargs)


@pytest.fixture
def make_client(build_app):
    def _make(role: str | None = "admin", gateway_kwargs=None, **settings):
        app = build_app(**settings)
        if role:
            app.dependency_overrides[get_current_user] = lambda: fake_user(role)
        gateway = offline_gateway(app, **(gateway_kwargs or {}))
        app.dependency_overrides[get_ai_gateway] = lambda: gateway
        return TestClient(app, raise_server_exceptions=False)

    return _make


def test_login_required(make_client):
    with make_client(role=None) as c:
        assert c.get("/api/v1/ai/status").status_code == 401
        assert c.post("/api/v1/ai/check").status_code == 401


@pytest.mark.parametrize("role", ["manager", "counsellor"])
def test_admins_only(make_client, role):
    with make_client(role=role) as c:
        response = c.post("/api/v1/ai/check")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden"


def test_switched_off_in_production(make_client):
    with make_client(app_env="production") as c:
        for response in (c.get("/api/v1/ai/status"), c.post("/api/v1/ai/check")):
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "not_found"


def test_status_without_secrets(make_client):
    with make_client(
        azure_ai_endpoint="https://lq-test.services.ai.azure.com",
        azure_ai_api_key="super-secret-key",
    ) as c:
        response = c.get("/api/v1/ai/status")
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "fake"
    assert body["endpoint_host"] == "lq-test.services.ai.azure.com"
    assert body["api_key_set"] is True
    assert "super-secret-key" not in response.text


def test_check_with_fake_provider(make_client):
    with make_client() as c:
        response = c.post("/api/v1/ai/check", json={"part": "both"})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True and body["provider"] == "fake"
    assert body["chat"]["ok"] and body["embed"]["detail"] == "1536 dimensions"


def test_check_without_body_tests_both(make_client):
    with make_client() as c:
        body = c.post("/api/v1/ai/check").json()
    assert body["chat"] and body["embed"]


def test_check_one_part_and_bad_input(make_client):
    with make_client() as c:
        body = c.post("/api/v1/ai/check", json={"part": "chat"}).json()
        assert body["embed"] is None
        bad = c.post("/api/v1/ai/check", json={"part": "everything"})
        assert bad.status_code == 422


def test_failed_check_is_reported_in_the_body(make_client):
    with make_client(gateway_kwargs={"chat_provider": ScriptedChat(FakeStatusError(401))}) as c:
        body = c.post("/api/v1/ai/check", json={"part": "chat"}).json()
    assert body["ok"] is False
    assert body["chat"]["error_code"] == "ai_auth"


def test_ai_errors_from_other_endpoints_use_the_standard_format(build_app):
    """An AIError that reaches an endpoint becomes the usual error response."""
    from fastapi import APIRouter

    from app.ai.errors import AIError

    app = build_app()
    router = APIRouter()

    @router.get("/_test/ai-busy")
    def busy():
        raise AIError("rate_limited", "429 from provider", retry_after=12)

    app.include_router(router)
    with TestClient(app) as c:
        response = c.get("/_test/ai-busy")
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "12"
    error = response.json()["error"]
    assert error["code"] == "ai_rate_limited"
    assert "provider" not in error["message"]
