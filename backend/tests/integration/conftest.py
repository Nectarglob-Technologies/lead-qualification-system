"""Database fixture for integration tests.

Each test gets a session inside a transaction that is ROLLED BACK afterwards, so tests never
leave data in your database, even if they call session.commit().
"""

from __future__ import annotations

import pytest


@pytest.fixture
def db_session():
    from sqlalchemy.orm import Session

    from app.db.session import get_engine

    connection = get_engine().connect()
    outer = connection.begin()
    # commit() inside a test only releases a savepoint; the outer transaction is rolled back
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def api_client(db_session, monkeypatch):
    """API client using your .env settings, with every request inside the rolled-back test
    transaction (nothing is left in the database)."""
    # This API client gets an isolated Redis rate-limit bucket. The rate limit itself is
    # tested separately in test_auth_flow.py with its own isolated address and low limit.
    import uuid

    from fastapi.testclient import TestClient

    from app.api.routes import auth as auth_routes
    from app.core.config import get_settings
    from app.db.session import get_db
    from app.main import create_app

    test_address = f"integration-{uuid.uuid4().hex}"
    monkeypatch.setattr(auth_routes, "client_address", lambda request: test_address)
    settings = get_settings().model_copy(update={"login_rate_limit_per_minute": 10_000})
    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:
        yield client


TEST_PASSWORD = "Blue-River-42!"


@pytest.fixture
def make_staff(db_session):
    """make_staff(role="counsellor", password=TEST_PASSWORD) -> StaffUser (rolled back later)."""
    import uuid

    from app.services.auth_service import create_staff_user

    def _make(role: str = "counsellor", password: str = TEST_PASSWORD, **fields):
        user = create_staff_user(
            db_session,
            full_name=fields.pop("full_name", f"Test {role.title()}"),
            email=fields.pop("email", f"{role}-{uuid.uuid4().hex[:8]}@example.com"),
            password=password,
            role=role,
        )
        for key, value in fields.items():
            setattr(user, key, value)
        db_session.flush()
        return user

    return _make


@pytest.fixture
def auth_headers(api_client, make_staff):
    """auth_headers(role) -> {"Authorization": "Bearer ..."} for a fresh user with that role."""

    def _headers(role: str = "counsellor") -> dict[str, str]:
        user = make_staff(role)
        response = api_client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _headers
