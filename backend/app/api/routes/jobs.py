"""Background jobs (Step 21): their schedule and last run (admins and managers).

GET /api/v1/system/jobs
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import require_roles
from app.api.schemas.jobs import JobsOut, JobStatusOut
from app.jobs.registry import JOBS
from app.jobs.runner import read_status
from app.models import StaffUser
from app.models.enums import StaffRole

router = APIRouter(prefix="/system", tags=["System"])
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]


def _blank(job) -> JobStatusOut:
    return JobStatusOut(name=job.name, description=job.description, schedule=job.schedule_text)


@router.get("/jobs", response_model=JobsOut, summary="Background jobs: schedule and last run")
def jobs(request: Request, _: Operator) -> JobsOut:
    settings = request.app.state.settings
    try:
        import redis

        client = redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=2, socket_timeout=2, decode_responses=True
        )
        rows = [
            JobStatusOut(
                name=job.name,
                description=job.description,
                schedule=job.schedule_text,
                **read_status(client, job.name),
            )
            for job in JOBS
        ]
    except Exception as exc:  # noqa: BLE001 - shown as a problem, never the Redis URL
        return JobsOut(
            redis_ok=False,
            problem=f"Memurai / Redis could not be read ({type(exc).__name__})",
            jobs=[_blank(job) for job in JOBS],
        )
    return JobsOut(redis_ok=True, jobs=rows)
