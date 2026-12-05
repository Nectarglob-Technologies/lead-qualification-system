"""Health endpoints: is the API running, and can it reach the database and Memurai?

GET /health/live   process is up (no dependencies checked)       always 200
GET /health/ready  database + Memurai reachable                   200 or 503
GET /health        full details incl. migration version           200 or 503
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import __version__
from app.core import health

router = APIRouter(tags=["Health"])


class ComponentStatus(BaseModel):
    ok: bool
    latency_ms: float
    error: str | None = None


class LiveResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadyResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    checks: dict[str, ComponentStatus]


class HealthResponse(ReadyResponse):
    app: str
    version: str
    environment: str
    migration_version: str | None


def _checks() -> dict[str, ComponentStatus]:
    return {
        "database": ComponentStatus(**vars(health.check_database())),
        "redis": ComponentStatus(**vars(health.check_redis())),
    }


def _respond(model: BaseModel, ok: bool) -> JSONResponse:
    return JSONResponse(model.model_dump(mode="json"), status_code=200 if ok else 503)


@router.get("/health/live", response_model=LiveResponse, summary="Is the API process running?")
def live() -> LiveResponse:
    return LiveResponse()


@router.get(
    "/health/ready",
    response_model=ReadyResponse,
    responses={503: {"model": ReadyResponse, "description": "Database or Memurai unavailable"}},
    summary="Can the API reach the database and Memurai?",
)
def ready() -> JSONResponse:
    checks = _checks()
    ok = all(c.ok for c in checks.values())
    return _respond(ReadyResponse(status="ok" if ok else "unavailable", checks=checks), ok)


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "A dependency is unavailable"}},
    summary="Full health details (version, environment, dependencies, migration)",
)
def details(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    checks = _checks()
    ok = all(c.ok for c in checks.values())
    body = HealthResponse(
        status="ok" if ok else "unavailable",
        checks=checks,
        app=settings.app_name,
        version=__version__,
        environment=settings.app_env,
        migration_version=health.migration_version() if checks["database"].ok else None,
    )
    return _respond(body, ok)
