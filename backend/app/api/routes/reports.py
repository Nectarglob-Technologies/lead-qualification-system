"""Reports and privacy requests (Part 4).

GET  /api/v1/reports/summary?days=30     funnel, sources, tiers, counsellors, campaigns,
                                         outcomes for leads that arrived in the period
GET  /api/v1/leads/{lead_id}/export      everything held about one student (admins)
POST /api/v1/leads/{lead_id}/erase       erasure request (admins; type the lead's name)
GET  /api/v1/system/problems             what needs attention now (admins, managers)
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from app.api.deps import SessionDep, require_roles
from app.api.schemas.common import ApiModel
from app.core.errors import BadRequestError, NotFoundError
from app.models import Lead, StaffUser
from app.models.enums import StaffRole
from app.services import monitoring_service, privacy_service, reports_service

router = APIRouter(tags=["Reports and privacy"])
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
Admin = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]


class EraseIn(ApiModel):
    confirm_name: str = Field(min_length=1, description="The lead's full name, as a check")
    reason: str = Field(min_length=3, max_length=300, examples=["Student asked by email"])


class ProblemOut(ApiModel):
    key: str
    level: str
    text: str


@router.get("/reports/summary", summary="Funnel and performance for a period")
def report_summary(
    session: SessionDep,
    _: Operator,
    days: Annotated[int, Query(ge=1, le=366)] = 30,
) -> dict[str, Any]:
    until = datetime.now(UTC)
    return reports_service.summary(session, until - timedelta(days=days), until)


@router.get("/leads/{lead_id}/export", summary="Data access request: everything about a lead")
def export_lead(lead_id: uuid.UUID, session: SessionDep, admin: Admin) -> dict[str, Any]:
    data = privacy_service.export_lead(session, lead_id, admin)
    session.commit()
    return data


@router.post("/leads/{lead_id}/erase", summary="Erasure request: remove a lead's personal data")
def erase_lead(lead_id: uuid.UUID, body: EraseIn, session: SessionDep, admin: Admin) -> dict:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise NotFoundError("Lead not found.")
    if (
        " ".join(body.confirm_name.split()).lower()
        != " ".join((lead.full_name or "").split()).lower()
    ):
        raise BadRequestError("The name does not match this lead's name.")
    counts = privacy_service.erase_lead(session, lead_id, admin, reason=body.reason)
    session.commit()
    return {"erased": True, **counts}


@router.get("/system/problems", response_model=list[ProblemOut], tags=["System"],
            summary="What needs attention now")  # fmt: skip
def system_problems(request: Request, session: SessionDep, _: Operator) -> list[ProblemOut]:
    settings = request.app.state.settings
    try:
        import redis

        client = redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=2, socket_timeout=2, decode_responses=True
        )
    except Exception:  # noqa: BLE001 - shown as a problem by monitoring_service
        client = None
    found = monitoring_service.problems(session, settings, client)
    return [ProblemOut(**item) for item in found]
