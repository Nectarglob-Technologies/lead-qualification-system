"""Admin tools for the AI gateway (Step 5).

    GET  /api/v1/ai/status   configuration overview, no secrets          (admin)
    POST /api/v1/ai/check    one tiny test call to the chat and/or embedding deployment (admin)

Both are switched off in production (they answer 404 there); use scripts\\ai_check.ps1 instead.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.ai.check import run_check, status_summary
from app.api.deps import AIGatewayDep, require_roles
from app.api.schemas.ai import AICheckIn, AICheckOut, AIPartOut, AIStatusOut
from app.api.schemas.common import ErrorResponse
from app.core.errors import NotFoundError
from app.models.enums import StaffRole


def not_in_production(request: Request) -> None:
    if request.app.state.settings.is_production:
        raise NotFoundError("This address does not exist.")


router = APIRouter(
    prefix="/ai",
    tags=["AI"],
    dependencies=[Depends(not_in_production), Depends(require_roles(StaffRole.ADMIN))],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Admins only"},
    },
)


@router.get("/status", response_model=AIStatusOut, summary="AI configuration (admin)")
def ai_status(request: Request, gateway: AIGatewayDep) -> AIStatusOut:
    return AIStatusOut(**status_summary(request.app.state.settings, gateway))


@router.post("/check", response_model=AICheckOut, summary="Test the AI deployments (admin)")
def ai_check(request: Request, gateway: AIGatewayDep, body: AICheckIn | None = None) -> AICheckOut:
    part = body.part if body else "both"
    results = run_check(gateway, part)
    return AICheckOut(
        provider=request.app.state.settings.ai_provider,
        ok=all(r.ok for r in results.values()),
        **{name: AIPartOut(**r.as_dict()) for name, r in results.items()},
    )
