"""Test app and client for API tests (no database or Memurai needed).

The app is built with test settings (not your .env), plus a few test-only routes under
/_test that trigger each kind of error on purpose.
"""

# No "from __future__ import annotations" here: the test routes below are defined inside a
# function, and FastAPI must see their real parameter types (not strings) to resolve them.

import pytest

try:
    import fastapi  # noqa: F401
    import httpx  # noqa: F401
except ImportError:  # FastAPI/httpx not installed: skip this folder
    collect_ignore_glob = ["test_*.py"]


TEST_JWT_SECRET = "api-unit-test-secret-key-0123456789-abcdef"


def make_settings(**overrides):
    from app.core.config import Settings

    values = {
        "app_env": "test",
        "log_format": "console",
        "log_level": "INFO",
        "jwt_secret_key": TEST_JWT_SECRET,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def add_test_routes(app) -> None:
    """Routes that exist only in tests, to trigger errors and paging on purpose."""
    import logging
    from typing import Annotated

    from fastapi import APIRouter, Depends, Query
    from pydantic import BaseModel
    from sqlalchemy.exc import IntegrityError

    from app.api.deps import CurrentUser, PageDep, require_roles
    from app.core.errors import ConflictError, NotFoundError

    router = APIRouter(prefix="/_test")
    log = logging.getLogger("app.test")

    class EchoIn(BaseModel):
        name: str
        age: int

    @router.get("/boom")
    def boom():
        raise RuntimeError("internal detail: SELECT * FROM lq.lead password=hunter2")

    @router.get("/missing")
    def missing():
        raise NotFoundError("Thing 'x' was not found.")

    @router.get("/conflict-app")
    def conflict_app():
        raise ConflictError("Email already used.", details={"field": "email"})

    @router.get("/conflict-db")
    def conflict_db():
        raise IntegrityError(
            "INSERT INTO lq.lead (crm_lead_id) VALUES ('CRM-1')",
            {},
            Exception('duplicate key value violates unique constraint "lead_crm_lead_id_key"'),
        )

    @router.get("/items")
    def items(count: Annotated[int, Query(ge=1, le=10)]):
        return {"count": count}

    @router.post("/echo")
    def echo(body: EchoIn):
        return body

    @router.get("/paged")
    def paged(paging: PageDep):
        return {"page": paging.page, "page_size": paging.page_size, "offset": paging.offset}

    @router.get("/log")
    def write_log():
        log.info("calling provider with token=abc123")
        return {"ok": True}

    @router.get("/any-user")
    def any_user(user: CurrentUser):
        return {"role": user.role}

    @router.get("/admin-only")
    def admin_only(user=Depends(require_roles("admin"))):  # noqa: B008
        return {"role": user.role}

    @router.get("/managers")
    def managers(user=Depends(require_roles("admin", "manager"))):  # noqa: B008
        return {"role": user.role}

    app.include_router(router)


@pytest.fixture
def build_app():
    """build_app(**settings_overrides) -> app with test routes."""

    def _build(**overrides):
        from app.main import create_app

        app = create_app(make_settings(**overrides))
        add_test_routes(app)
        return app

    return _build


@pytest.fixture
def client(build_app):
    from fastapi.testclient import TestClient

    with TestClient(build_app(), raise_server_exceptions=False) as test_client:
        yield test_client
