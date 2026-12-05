"""The FastAPI application.

Start it with:  scripts\\run_api.ps1
(uvicorn runs create_app() as a factory: uvicorn app.main:create_app --factory)

create_app() builds a fresh app, so tests can create one with their own settings.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

from app import __version__
from app.api.middleware import RequestContextMiddleware
from app.api.router import api_router
from app.api.routes import health
from app.api.routes.email_links import router as email_link_router
from app.api.routes.whatsapp_webhooks import router as whatsapp_webhook_router
from app.api.schemas.common import ErrorResponse
from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import setup_logging
from app.core.redis import close_redis
from app.core.request_context import REQUEST_ID_HEADER
from app.db.session import get_engine

logger = logging.getLogger("app")


class SPAStaticFiles(StaticFiles):
    """Serve the React app's index for client-side routes, keeping API misses as 404s."""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as error:
            spa_routes = {
                "",
                "login",
                "status",
                "account",
                "leads",
                "duplicates",
                "imports",
                "suppression",
                "console",
                "campaigns",
                "my-leads",
                "staff",
                "templates",
                "reports",
            }
            if error.status_code != 404 or path.split("/", 1)[0] not in spa_routes:
                raise
            return await super().get_response("index.html", scope)


DESCRIPTION = """
API of the **Lead Qualification Agent**: re-engages raw student leads, qualifies and scores
them, and routes high-potential leads to counsellors.

* Every response carries an `X-Request-ID` header; quote it when reporting a problem.
* Every error has the same shape: `{"error": {"code", "message", "details", "request_id"}}`.
* Lists are paged with `?page=1&page_size=50`.
* Log in with **Authorize** (top right): enter your email in the *username* field.
"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    logger.info(
        "Starting %s %s (env=%s, db=%s, redis=%s, docs=%s)",
        settings.app_name,
        __version__,
        settings.app_env,
        settings.database_url_masked,
        settings.redis_url,
        "on" if settings.docs_enabled else "off",
    )
    yield
    # Close shared connections cleanly (only if they were ever created)
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    close_redis()
    logger.info("Stopped %s", settings.app_name)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    try:
        settings.check_api_secrets()  # refuse to start without a strong JWT_SECRET_KEY
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    setup_logging(settings)

    docs = settings.docs_enabled
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=DESCRIPTION,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
        lifespan=lifespan,
        responses={
            422: {"model": ErrorResponse, "description": "Invalid input"},
            500: {"model": ErrorResponse, "description": "Unexpected error"},
        },
    )
    app.state.settings = settings

    register_exception_handlers(app)

    # Middleware: the last one added runs first (outermost)
    origins = settings.cors_origin_list
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=[REQUEST_ID_HEADER],
        )
    app.add_middleware(RequestContextMiddleware)

    app.include_router(health.router)
    app.include_router(whatsapp_webhook_router)
    app.include_router(email_link_router)
    app.include_router(api_router)
    frontend = Path(PROJECT_ROOT) / "frontend" / "dist"
    if settings.is_production and settings.serve_frontend and (frontend / "index.html").is_file():
        app.mount("/", SPAStaticFiles(directory=frontend, html=True), name="frontend")
    return app
