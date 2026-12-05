"""Staff management (Step 6).

    GET  /api/v1/staff                         list, filters, workload    admin, manager
    GET  /api/v1/staff/{id}                    one person + workload      admin, manager
    POST /api/v1/staff                         create (initial password)  admin
    PATCH /api/v1/staff/{id}                   edit profile / role        admin
    POST /api/v1/staff/{id}/deactivate         block + log out            admin
    POST /api/v1/staff/{id}/activate           allow login again          admin
    POST /api/v1/staff/{id}/reset-password     new password + unlock      admin
    PUT  /api/v1/staff/{id}/availability       on / off shift             admin, manager
    PUT  /api/v1/staff/me/availability         my own shift status        anyone logged in

Your own profile: GET /api/v1/auth/me (Step 4).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, PageDep, SessionDep, get_current_user, require_roles
from app.api.schemas.common import ErrorResponse, Page
from app.api.schemas.staff import (
    AvailabilityIn,
    DeactivateOut,
    ResetPasswordIn,
    StaffCreateIn,
    StaffOut,
    StaffUpdateIn,
)
from app.models import StaffUser
from app.models.enums import StaffRole
from app.services import staff_service

router = APIRouter(
    prefix="/staff",
    tags=["Staff"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Your role does not allow this"},
    },
)

AdminUser = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]
AdminOrManager = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
NOT_FOUND = {404: {"model": ErrorResponse, "description": "Staff member not found"}}
CONFLICT = {409: {"model": ErrorResponse, "description": "Email in use, or last-admin rule"}}


def to_out(user: StaffUser, open_leads: int) -> StaffOut:
    out = StaffOut.model_validate(user)
    out.open_leads = open_leads
    out.free_capacity = max(user.max_open_leads - open_leads, 0)
    return out


def _one(session, user: StaffUser) -> StaffOut:
    return to_out(user, staff_service.open_lead_counts(session, [user.id])[user.id])


# --- my own availability (declared before /{staff_id} routes) -----------------------------
@router.put("/me/availability", response_model=StaffOut, summary="Set my own shift status")
def set_my_availability(body: AvailabilityIn, session: SessionDep, user: CurrentUser) -> StaffOut:
    staff_service.set_availability(session, user, body.is_available, actor=user)
    session.commit()
    return _one(session, user)


# --- reading --------------------------------------------------------------------------
@router.get("", response_model=Page[StaffOut], summary="List staff (paged, with workload)")
def list_staff(
    session: SessionDep,
    paging: PageDep,
    _: AdminOrManager,
    role: Annotated[StaffRole | None, Query(description="Only this role")] = None,
    active: Annotated[bool | None, Query(description="Active (true) or inactive (false)")] = None,
    available: Annotated[bool | None, Query(description="On shift (true) or off")] = None,
    language: Annotated[
        str | None, Query(min_length=2, max_length=3, description="Speaks this language, e.g. hi")
    ] = None,
    programme: Annotated[
        str | None,
        Query(min_length=1, max_length=50, description="Handles this programme (or all)"),
    ] = None,
    q: Annotated[
        str | None, Query(min_length=1, max_length=100, description="Search in name and email")
    ] = None,
) -> Page[StaffOut]:
    stmt = staff_service.staff_query(
        role=str(role) if role else None,
        active=active,
        available=available,
        language=language,
        programme=programme,
        q=q,
    )
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    users = session.scalars(stmt.limit(paging.page_size).offset(paging.offset)).all()
    counts = staff_service.open_lead_counts(session, [u.id for u in users])
    return Page[StaffOut].create([to_out(u, counts[u.id]) for u in users], total, paging)


@router.get(
    "/{staff_id}", response_model=StaffOut, responses=NOT_FOUND, summary="Get one staff member"
)
def get_staff(staff_id: uuid.UUID, session: SessionDep, _: AdminOrManager) -> StaffOut:
    return _one(session, staff_service.get_staff(session, staff_id))


# --- changes (admin) --------------------------------------------------------------------
@router.post(
    "",
    response_model=StaffOut,
    status_code=status.HTTP_201_CREATED,
    responses={**CONFLICT, 400: {"model": ErrorResponse, "description": "Rule not met"}},
    summary="Create a staff member",
)
def create_staff(body: StaffCreateIn, session: SessionDep, admin: AdminUser) -> StaffOut:
    user = staff_service.create_staff(
        session,
        full_name=body.full_name,
        email=body.email,
        password=body.password,
        role=str(body.role),
        profile=body.profile(),
        actor=admin,
    )
    session.commit()
    return _one(session, user)


@router.patch(
    "/{staff_id}",
    response_model=StaffOut,
    responses={**NOT_FOUND, **CONFLICT},
    summary="Edit a staff member (send only the fields to change)",
)
def update_staff(
    staff_id: uuid.UUID, body: StaffUpdateIn, session: SessionDep, admin: AdminUser
) -> StaffOut:
    user = staff_service.get_staff(session, staff_id)
    staff_service.update_staff(session, user, body.changes(), actor=admin)
    session.commit()
    return _one(session, user)


@router.post(
    "/{staff_id}/deactivate",
    response_model=DeactivateOut,
    responses={**NOT_FOUND, **CONFLICT},
    summary="Deactivate (blocks login and new leads, logs them out)",
)
def deactivate_staff(staff_id: uuid.UUID, session: SessionDep, admin: AdminUser) -> DeactivateOut:
    user = staff_service.get_staff(session, staff_id)
    open_leads = staff_service.deactivate_staff(session, user, actor=admin)
    session.commit()
    return DeactivateOut(staff=to_out(user, open_leads), leads_to_reassign=open_leads)


@router.post(
    "/{staff_id}/activate", response_model=StaffOut, responses=NOT_FOUND, summary="Activate again"
)
def activate_staff(staff_id: uuid.UUID, session: SessionDep, admin: AdminUser) -> StaffOut:
    user = staff_service.get_staff(session, staff_id)
    staff_service.activate_staff(session, user, actor=admin)
    session.commit()
    return _one(session, user)


@router.post(
    "/{staff_id}/reset-password",
    response_model=StaffOut,
    responses=NOT_FOUND,
    summary="Set a new password and unlock the account",
)
def reset_password(
    staff_id: uuid.UUID, body: ResetPasswordIn, session: SessionDep, admin: AdminUser
) -> StaffOut:
    user = staff_service.get_staff(session, staff_id)
    staff_service.reset_staff_password(session, user, body.new_password, actor=admin)
    session.commit()
    return _one(session, user)


@router.put(
    "/{staff_id}/availability",
    response_model=StaffOut,
    responses=NOT_FOUND,
    summary="Set someone on or off shift",
)
def set_availability(
    staff_id: uuid.UUID, body: AvailabilityIn, session: SessionDep, actor: AdminOrManager
) -> StaffOut:
    user = staff_service.get_staff(session, staff_id)
    staff_service.set_availability(session, user, body.is_available, actor=actor)
    session.commit()
    return _one(session, user)
