"""Programme catalogue (read since Step 3, managed since Step 7).

    GET    /api/v1/programmes                     paged list (?active ?q ?level ?mode ?university)
    GET    /api/v1/programmes/{code}              detail: rule, intakes, current offers
    POST   /api/v1/programmes                     create                           admin
    PATCH  /api/v1/programmes/{code}              change only the fields sent      admin
    POST   /api/v1/programmes/{code}/deactivate   instead of delete                admin
    POST   /api/v1/programmes/{code}/activate                                      admin
    PUT    /api/v1/programmes/{code}/eligibility  create or replace the rule       admin
    DELETE /api/v1/programmes/{code}/eligibility  remove the rule                  admin
    POST   /api/v1/programmes/import              CSV upload (dry run by default)  admin

Reading needs a login (any role); changes are admins only.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, Query, Response, UploadFile, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.api.deps import PageDep, SessionDep, get_current_user, require_roles
from app.api.pagination import paginate
from app.api.schemas.catalogue import (
    EligibilityIn,
    EligibilityOut,
    OfferOut,
    ProgrammeCreateIn,
    ProgrammeImportReportOut,
    ProgrammeUpdateIn,
)
from app.api.schemas.common import ErrorResponse, Page
from app.api.schemas.programmes import ProgrammeDetail, ProgrammeSummary
from app.core.errors import BadRequestError, NotFoundError
from app.models import Programme, StaffUser
from app.models.enums import ProgrammeLevel, ProgrammeMode, StaffRole
from app.services import catalogue_service as cat
from app.services import programme_import

router = APIRouter(
    prefix="/programmes",
    tags=["Programmes"],
    dependencies=[Depends(get_current_user)],  # every programme endpoint needs a login
    responses={401: {"model": ErrorResponse, "description": "Not logged in"}},
)

AdminUser = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]
CodePath = Annotated[str, Path(min_length=1, max_length=50, description="Programme code")]
ADMIN_ERRORS = {
    403: {"model": ErrorResponse, "description": "Admins only"},
    404: {"model": ErrorResponse, "description": "Programme not found"},
    409: {"model": ErrorResponse, "description": "Code exists, or alias used elsewhere"},
}


def _like_pattern(text: str) -> str:
    """Search text as a LIKE pattern, with % and _ treated as normal characters."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _detail(session, code: str) -> ProgrammeDetail:
    programme = session.scalars(
        select(Programme)
        .where(Programme.code == code)
        .options(selectinload(Programme.eligibility_rule), selectinload(Programme.intakes))
    ).first()
    if programme is None:
        raise NotFoundError(f"Programme '{code}' was not found.")
    detail = ProgrammeDetail.model_validate(programme)
    offers = cat.current_offers(session, programme.code, cat.today_in_india())
    detail.current_offers = [OfferOut.model_validate(o) for o in offers]
    return detail


# --- reading ------------------------------------------------------------------------------
@router.get("", response_model=Page[ProgrammeSummary], summary="List programmes (paged)")
def list_programmes(
    session: SessionDep,
    paging: PageDep,
    active: Annotated[
        bool | None, Query(description="Only active (true) or inactive (false)")
    ] = None,
    q: Annotated[
        str | None, Query(min_length=1, max_length=100, description="Search in code and name")
    ] = None,
    level: Annotated[ProgrammeLevel | None, Query(description="ug, pg, diploma ...")] = None,
    mode: Annotated[ProgrammeMode | None, Query(description="online, hybrid ...")] = None,
    university: Annotated[
        str | None, Query(min_length=1, max_length=200, description="Exact name, any case")
    ] = None,
) -> Page[ProgrammeSummary]:
    stmt = select(Programme).order_by(Programme.code)
    if active is not None:
        stmt = stmt.where(Programme.is_active.is_(active))
    if q:
        pattern = _like_pattern(q.strip())
        stmt = stmt.where(
            or_(
                Programme.code.ilike(pattern, escape="\\"),
                Programme.name.ilike(pattern, escape="\\"),
            )
        )
    if level:
        stmt = stmt.where(Programme.level == str(level))
    if mode:
        stmt = stmt.where(Programme.mode == str(mode))
    if university:
        stmt = stmt.where(func.lower(Programme.university) == university.strip().lower())
    return paginate(session, stmt, paging, ProgrammeSummary)


# --- CSV import (declared before /{code} routes) ----------------------------------------
@router.post(
    "/import",
    response_model=ProgrammeImportReportOut,
    responses={
        400: {"model": ErrorResponse, "description": "The file cannot be read"},
        403: {"model": ErrorResponse, "description": "Admins only"},
    },
    summary="Import programmes from CSV (dry run unless dry_run=false)",
)
def import_programmes(
    session: SessionDep,
    admin: AdminUser,
    file: Annotated[UploadFile, File(description="CSV UTF-8 file, one row per programme")],
    dry_run: Annotated[
        bool, Query(description="true = report only, nothing saved (default)")
    ] = True,
) -> ProgrammeImportReportOut:
    content = file.file.read(programme_import.MAX_BYTES + 1)
    try:
        report = programme_import.import_programmes(session, content, dry_run=dry_run, actor=admin)
    except programme_import.ImportFileError as error:
        raise BadRequestError(str(error)) from error
    if report.saved:
        session.commit()
    else:
        session.rollback()  # a dry run never leaves anything behind
    return ProgrammeImportReportOut.model_validate(report.as_dict())


@router.get(
    "/{code}",
    response_model=ProgrammeDetail,
    responses={404: {"model": ErrorResponse, "description": "Programme not found"}},
    summary="Get one programme",
)
def get_programme(session: SessionDep, code: CodePath) -> ProgrammeDetail:
    return _detail(session, code)


# --- changes (admin) ----------------------------------------------------------------------
@router.post(
    "",
    response_model=ProgrammeDetail,
    status_code=status.HTTP_201_CREATED,
    responses=ADMIN_ERRORS,
    summary="Create a programme",
)
def create_programme(
    body: ProgrammeCreateIn, session: SessionDep, admin: AdminUser
) -> ProgrammeDetail:
    cat.create_programme(session, body.code, body.values(), admin, is_active=body.is_active)
    session.commit()
    return _detail(session, body.code)


@router.patch(
    "/{code}",
    response_model=ProgrammeDetail,
    responses=ADMIN_ERRORS,
    summary="Edit a programme (send only the fields to change)",
)
def update_programme(
    code: CodePath, body: ProgrammeUpdateIn, session: SessionDep, admin: AdminUser
) -> ProgrammeDetail:
    programme = cat.get_programme(session, code)
    cat.update_programme(session, programme, body.changes(), admin)
    session.commit()
    return _detail(session, programme.code)


@router.post(
    "/{code}/deactivate",
    response_model=ProgrammeDetail,
    responses=ADMIN_ERRORS,
    summary="Deactivate (instead of delete)",
)
def deactivate_programme(code: CodePath, session: SessionDep, admin: AdminUser) -> ProgrammeDetail:
    programme = cat.get_programme(session, code)
    cat.set_programme_active(session, programme, False, admin)
    session.commit()
    return _detail(session, programme.code)


@router.post(
    "/{code}/activate",
    response_model=ProgrammeDetail,
    responses=ADMIN_ERRORS,
    summary="Activate again (its aliases must still be free)",
)
def activate_programme(code: CodePath, session: SessionDep, admin: AdminUser) -> ProgrammeDetail:
    programme = cat.get_programme(session, code)
    cat.set_programme_active(session, programme, True, admin)
    session.commit()
    return _detail(session, programme.code)


@router.put(
    "/{code}/eligibility",
    response_model=EligibilityOut,
    responses=ADMIN_ERRORS,
    summary="Create or replace the eligibility rule",
)
def put_eligibility(
    code: CodePath, body: EligibilityIn, session: SessionDep, admin: AdminUser
) -> EligibilityOut:
    programme = cat.get_programme(session, code)
    rule, _ = cat.put_eligibility(session, programme, body.values(), admin)
    session.commit()
    return EligibilityOut.model_validate(rule)


@router.delete(
    "/{code}/eligibility",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=ADMIN_ERRORS,
    summary="Remove the eligibility rule",
)
def delete_eligibility(code: CodePath, session: SessionDep, admin: AdminUser) -> Response:
    programme = cat.get_programme(session, code)
    cat.delete_eligibility(session, programme, admin)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
