"""Suppression list (Step 12): phones and emails that must never be contacted.

    GET    /api/v1/suppression          paged (?q)                          admins, managers
    POST   /api/v1/suppression          add a phone and/or email            admins, managers
    DELETE /api/v1/suppression/{id}     remove (only for mistakes)          admins

Leads with a suppressed phone or email are excluded (reason opted_out) every time leads are
processed, including leads imported again later.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, or_, select

from app.api.deps import PageDep, SessionDep, get_current_user, require_roles
from app.api.pagination import paginate
from app.api.schemas.common import ErrorResponse, Page
from app.api.schemas.leads import SuppressionIn, SuppressionOut
from app.core.errors import BadRequestError, NotFoundError
from app.models import StaffUser, SuppressionEntry
from app.models.enums import StaffRole
from app.services import lead_cleaning
from app.services.changes import audit
from app.services.lead_parsing import parse_email, parse_lead_phone

router = APIRouter(
    prefix="/suppression",
    tags=["Suppression list"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
AdminUser = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]


@router.get("", response_model=Page[SuppressionOut])
def list_entries(
    session: SessionDep,
    paging: PageDep,
    _: Operator,
    q: Annotated[str | None, Query(min_length=3, max_length=100)] = None,
) -> Page[SuppressionOut]:
    stmt = select(SuppressionEntry).order_by(SuppressionEntry.id.desc())
    if q:
        phone = parse_lead_phone(q)
        conditions = [func.lower(SuppressionEntry.email).contains(q.strip().lower())]
        if phone.valid:
            conditions.append(SuppressionEntry.phone_e164 == phone.e164)
        stmt = stmt.where(or_(*conditions))
    return paginate(session, stmt, paging, SuppressionOut)


@router.post("", response_model=SuppressionOut, status_code=201)
def add_entry(body: SuppressionIn, session: SessionDep, operator: Operator) -> SuppressionOut:
    phone = parse_lead_phone(body.phone) if body.phone else None
    if phone is not None and not phone.valid:
        raise BadRequestError(f"Phone: {phone.issue}.")
    email = parse_email(body.email) if body.email else None
    if email is not None and email.email is None:
        raise BadRequestError("Email is empty.")
    entry = lead_cleaning.add_suppression(
        session,
        phone=phone.e164 if phone else None,
        email=email.email if email else None,
        reason=body.reason,
        actor=operator,
    )
    session.commit()
    return SuppressionOut.model_validate(entry)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(entry_id: int, session: SessionDep, admin: AdminUser) -> Response:
    entry = session.get(SuppressionEntry, entry_id)
    if entry is None:
        raise NotFoundError("Suppression entry not found.")
    before = {"phone": entry.phone_e164, "email": entry.email, "reason": entry.reason}
    session.delete(entry)
    audit(session, "suppression_list", entry_id, "delete", admin, before=before)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
