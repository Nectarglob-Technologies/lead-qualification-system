"""Intakes (Step 7): when programmes start and their application deadlines.

GET   /api/v1/intakes          paged (?programme ?open ?include_general)   anyone logged in
GET   /api/v1/intakes/{id}                                                 anyone logged in
POST  /api/v1/intakes          create (no programme = all programmes)       admin
PATCH /api/v1/intakes/{id}     change, or close with {"is_open": false}     admin
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import PageDep, SessionDep, get_current_user, require_roles
from app.api.pagination import paginate
from app.api.schemas.catalogue import IntakeCreateIn, IntakeOut, IntakeUpdateIn
from app.api.schemas.common import ErrorResponse, Page
from app.models import StaffUser
from app.models.enums import StaffRole
from app.services import catalogue_service as cat

router = APIRouter(
    prefix="/intakes",
    tags=["Intakes"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"model": ErrorResponse, "description": "Not logged in"}},
)
AdminUser = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]
ERRORS = {
    403: {"model": ErrorResponse, "description": "Admins only"},
    404: {"model": ErrorResponse, "description": "Intake not found"},
    409: {"model": ErrorResponse, "description": "Same intake name already exists"},
}


@router.get("", response_model=Page[IntakeOut], summary="List intakes (paged)")
def list_intakes(
    session: SessionDep,
    paging: PageDep,
    programme: Annotated[
        str | None, Query(min_length=1, max_length=50, description="For this programme")
    ] = None,
    is_open: Annotated[
        bool | None, Query(alias="open", description="Open (true) or closed (false)")
    ] = None,
    include_general: Annotated[
        bool, Query(description="With ?programme: also intakes for all programmes")
    ] = True,
) -> Page[IntakeOut]:
    stmt = cat.intake_query(programme=programme, open_=is_open, include_general=include_general)
    return paginate(session, stmt, paging, IntakeOut)


@router.get("/{intake_id}", response_model=IntakeOut, responses=ERRORS, summary="Get one intake")
def get_intake(intake_id: int, session: SessionDep) -> IntakeOut:
    return IntakeOut.model_validate(cat.get_intake(session, intake_id))


@router.post(
    "",
    response_model=IntakeOut,
    status_code=status.HTTP_201_CREATED,
    responses=ERRORS,
    summary="Create an intake",
)
def create_intake(body: IntakeCreateIn, session: SessionDep, admin: AdminUser) -> IntakeOut:
    intake = cat.create_intake(session, body.model_dump(), admin)
    session.commit()
    return IntakeOut.model_validate(intake)


@router.patch(
    "/{intake_id}", response_model=IntakeOut, responses=ERRORS, summary="Edit or close an intake"
)
def update_intake(
    intake_id: int, body: IntakeUpdateIn, session: SessionDep, admin: AdminUser
) -> IntakeOut:
    intake = cat.get_intake(session, intake_id)
    cat.update_intake(session, intake, body.changes(), admin)
    session.commit()
    return IntakeOut.model_validate(intake)
