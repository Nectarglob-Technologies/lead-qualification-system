"""App creation, routes, docs switch, security headers and CORS."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.middleware import SECURITY_HEADERS


def paths(app) -> set[str]:
    # Read from the OpenAPI spec (public API). app.routes internals changed in newer FastAPI.
    return set(app.openapi()["paths"])


def test_routes_are_registered(build_app):
    app = build_app()
    assert {"/health/live", "/health/ready", "/health"} <= paths(app)
    assert {"/api/v1/programmes", "/api/v1/programmes/{code}"} <= paths(app)
    assert {
        "/api/v1/auth/login",
        "/api/v1/auth/token",
        "/api/v1/auth/me",
        "/api/v1/auth/change-password",
        "/api/v1/auth/logout",
    } <= paths(app)
    assert {"/api/v1/ai/status", "/api/v1/ai/check"} <= paths(app)
    assert {
        "/api/v1/staff",
        "/api/v1/staff/{staff_id}",
        "/api/v1/staff/{staff_id}/deactivate",
        "/api/v1/staff/{staff_id}/activate",
        "/api/v1/staff/{staff_id}/reset-password",
        "/api/v1/staff/{staff_id}/availability",
        "/api/v1/staff/me/availability",
    } <= paths(app)
    assert {
        "/api/v1/programmes/import",
        "/api/v1/programmes/{code}/deactivate",
        "/api/v1/programmes/{code}/activate",
        "/api/v1/programmes/{code}/eligibility",
        "/api/v1/intakes",
        "/api/v1/intakes/{intake_id}",
        "/api/v1/offers",
        "/api/v1/offers/{offer_id}",
    } <= paths(app)
    assert {
        "/api/v1/qualification/data-points",
        "/api/v1/qualification/check",
        "/api/v1/qualification/programmes/{code}/data-points/{point_id}",
        "/api/v1/scoring/configs",
        "/api/v1/scoring/configs/{config_id}/activate",
        "/api/v1/scoring/rollback",
        "/api/v1/templates/{template_id}/approve",
        "/api/v1/cadences/{cadence_id}/steps",
        "/api/v1/campaigns/{campaign_id}",
    } <= paths(app)
    assert {  # Steps 11-14
        "/api/v1/imports",
        "/api/v1/imports/fields",
        "/api/v1/imports/leads",
        "/api/v1/imports/crm-history",
        "/api/v1/imports/{batch_id}",
        "/api/v1/leads",
        "/api/v1/leads/possible-duplicates",
        "/api/v1/leads/process",
        "/api/v1/leads/{lead_id}",
        "/api/v1/leads/{lead_id}/merge",
        "/api/v1/leads/{lead_id}/not-duplicate",
        "/api/v1/leads/{lead_id}/consent",
        "/api/v1/leads/{lead_id}/lift-opt-out",
        "/api/v1/suppression",
        "/api/v1/suppression/{entry_id}",
    } <= paths(app)
    assert {  # Step 15
        "/api/v1/knowledge/documents",
        "/api/v1/knowledge/documents/manual",
        "/api/v1/knowledge/documents/{document_id}",
        "/api/v1/knowledge/documents/{document_id}/reprocess",
        "/api/v1/knowledge/documents/{document_id}/archive",
        "/api/v1/knowledge/documents/{document_id}/restore",
        "/api/v1/knowledge/search",
        "/api/v1/knowledge/reembed",
    } <= paths(app)
    assert {  # Step 16
        "/api/v1/leads/{lead_id}/eligibility/check",
        "/api/v1/leads/{lead_id}/eligibility",
        "/api/v1/leads/{lead_id}/eligibility/review",
        "/api/v1/eligibility/check",
        "/api/v1/eligibility/recheck",
    } <= paths(app)
    assert {  # Step 18
        "/api/v1/console/test-leads",
        "/api/v1/console/test-leads/{lead_id}",
        "/api/v1/console/test-leads/{lead_id}/messages",
        "/api/v1/console/test-leads/{lead_id}/reset",
    } <= paths(app)
    assert {  # Step 17a
        "/api/v1/conversations",
        "/api/v1/conversations/{conversation_id}/messages",
        "/api/v1/conversations/{conversation_id}",
    } <= paths(app)
    assert {  # Step 19
        "/api/v1/conversations/{conversation_id}/analyse",
        "/api/v1/conversations/{conversation_id}/analysis",
        "/api/v1/console/test-leads/{lead_id}/analyse",
    } <= paths(app)
    assert "/api/v1/system/jobs" in paths(app)  # Step 21
    assert {  # Step 22
        "/api/v1/campaigns/{campaign_id}/detail",
        "/api/v1/campaigns/{campaign_id}/launch",
        "/api/v1/campaigns/{campaign_id}/pause",
        "/api/v1/campaigns/{campaign_id}/resume",
    } <= paths(app)
    assert {  # Part 3: counsellor routing
        "/api/v1/my-leads",
        "/api/v1/my-leads/{lead_id}",
        "/api/v1/leads/{lead_id}/outcomes",
        "/api/v1/leads/{lead_id}/assign",
        "/api/v1/counsellors",
    } <= paths(app)
    assert {  # Email Phase A
        "/api/v1/leads/{lead_id}/email-invitation",
        "/api/v1/email/status",
    } <= paths(app)
    assert not any(path.startswith("/e/") for path in paths(app))  # public pages: not in docs
    assert {  # WhatsApp review (Part A fixes)
        "/api/v1/whatsapp/review",
        "/api/v1/whatsapp/review/{event_id}/retry",
    } <= paths(app)
    assert {  # Step 20
        "/api/v1/leads/{lead_id}/score",
        "/api/v1/leads/{lead_id}/scores",
        "/api/v1/scoring/rescore",
        "/api/v1/console/test-leads/{lead_id}/score",
    } <= paths(app)


def test_settings_are_available_to_endpoints(build_app):
    app = build_app(page_size_default=20)
    assert app.state.settings.page_size_default == 20


def test_docs_available_in_development(build_app):
    with TestClient(build_app(app_env="development")) as c:
        assert c.get("/docs").status_code == 200
        assert c.get("/redoc").status_code == 200
        spec = c.get("/openapi.json").json()
        assert "/api/v1/programmes" in spec["paths"]
        assert "ErrorResponse" in spec["components"]["schemas"]


def test_docs_hidden_in_production(build_app):
    with TestClient(build_app(app_env="production")) as c:
        for path in ("/docs", "/redoc", "/openapi.json"):
            response = c.get(path)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "not_found"


def test_docs_can_be_forced_on_in_production(build_app):
    with TestClient(build_app(app_env="production", api_docs_enabled=True)) as c:
        assert c.get("/docs").status_code == 200


def test_security_headers_on_every_response(client):
    for path in ("/health/live", "/does-not-exist", "/_test/boom"):
        response = client.get(path)
        for name, value in SECURITY_HEADERS.items():
            assert response.headers.get(name) == value, (path, name)


def test_cors_off_by_default(client):
    response = client.get("/health/live", headers={"Origin": "http://localhost:5173"})
    assert "access-control-allow-origin" not in response.headers


def test_cors_allows_only_configured_origins(build_app):
    with TestClient(build_app(cors_origins="http://localhost:5173")) as c:
        allowed = c.get("/health/live", headers={"Origin": "http://localhost:5173"})
        assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert "x-request-id" in allowed.headers["access-control-expose-headers"].lower()

        other = c.get("/health/live", headers={"Origin": "http://evil.example.com"})
        assert "access-control-allow-origin" not in other.headers

        preflight = c.options(
            "/api/v1/programmes",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
        )
        assert preflight.status_code == 200


def test_email_link_pages_answer_html_without_login(build_app):
    """An unknown link gets a friendly HTML page (404), never JSON, and needs no login."""
    from fastapi.testclient import TestClient

    with TestClient(build_app()) as client:
        for path in ("/e/u/not-a-token", "/e/c/not-a-token"):
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 404
            assert response.headers["content-type"].startswith("text/html")
            assert "This link is not valid" in response.text
            assert response.headers["x-robots-tag"] == "noindex, nofollow"


def test_frontend_spa_serves_client_routes_without_masking_api_404s(tmp_path, monkeypatch):
    import app.main as main
    from app.core.config import Settings

    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>LQA SPA</title>", encoding="utf-8")
    monkeypatch.setattr(main, "PROJECT_ROOT", tmp_path)
    settings = Settings(
        _env_file=None,
        app_env="production",
        jwt_secret_key="api-unit-test-secret-key-0123456789-abcdef",
    )
    with TestClient(main.create_app(settings)) as client:
        assert "LQA SPA" in client.get("/reports").text
        assert client.get("/api/v1/does-not-exist").status_code == 404
        assert client.get("/e/u/not-a-token").status_code == 404


def test_jobs_status_reports_an_unreachable_redis_without_its_address(build_app, monkeypatch):
    """Redis down: 200 with redis_ok false and the job list, never the Redis URL."""
    pytest = __import__("pytest")
    pytest.importorskip("redis")
    from fastapi.testclient import TestClient

    from app.api.deps import get_current_user
    from app.models.enums import StaffRole

    app = build_app(redis_url="redis://:topsecret@127.0.0.1:1/0")

    class Manager:
        role = StaffRole.MANAGER
        is_active = True

    app.dependency_overrides[get_current_user] = lambda: Manager()
    with TestClient(app) as client:
        response = client.get("/api/v1/system/jobs")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["redis_ok"] is False and "topsecret" not in response.text
    assert {job["name"] for job in body["jobs"]} >= {"whatsapp_round", "nightly_rescore"}
