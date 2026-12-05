"""Qualification setup (Step 8): data points, answer points, questions, programme differences.

    GET   /api/v1/qualification/data-points                 all, with options and questions
    GET   /api/v1/qualification/data-points/{id}
    POST  /api/v1/qualification/data-points                                         admin
    PATCH /api/v1/qualification/data-points/{id}            (is_active=false to retire) admin
    POST  /api/v1/qualification/data-points/{id}/options    add an answer option    admin
    PATCH /api/v1/qualification/options/{id}                points, label ...       admin
    POST  /api/v1/qualification/data-points/{id}/questions  add a language/channel  admin
    PATCH /api/v1/qualification/questions/{id}                                      admin
    GET   /api/v1/qualification/programmes/{code}           what applies to that programme
    PUT   /api/v1/qualification/programmes/{code}/data-points/{id}   difference     admin
    DELETE /api/v1/qualification/programmes/{code}/data-points/{id}                 admin
    GET   /api/v1/qualification/check[?programme=CODE]      do the points add up?

Reading: admins and managers. Changes: admins.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.api.deps import SessionDep, get_current_user, require_roles
from app.api.schemas.common import ErrorResponse
from app.api.schemas.qualification import (
    AnswerOptionCreateIn,
    AnswerOptionOut,
    AnswerOptionUpdateIn,
    DataPointCreateIn,
    DataPointOut,
    DataPointUpdateIn,
    EffectiveDataPointOut,
    ProgrammeDataPointIn,
    ProgrammeDataPointOut,
    QuestionCreateIn,
    QuestionOut,
    QuestionUpdateIn,
    SetupCheckOut,
)
from app.models import StaffUser
from app.models.enums import Dimension, StaffRole
from app.services import qualification_service as qs

router = APIRouter(
    prefix="/qualification",
    tags=["Qualification setup"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Your role does not allow this"},
    },
)
Reader = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
AdminUser = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]
CodePath = Annotated[str, Path(min_length=1, max_length=50, description="Programme code")]
ERRORS = {
    400: {"model": ErrorResponse, "description": "A rule is not met"},
    404: {"model": ErrorResponse, "description": "Not found"},
    409: {"model": ErrorResponse, "description": "Already exists"},
}


def _point_out(session, point_id: int) -> DataPointOut:
    return DataPointOut.model_validate(qs.get_data_point(session, point_id))


# --- data points --------------------------------------------------------------------------
@router.get("/data-points", response_model=list[DataPointOut], summary="List data points")
def list_data_points(
    session: SessionDep,
    _: Reader,
    dimension: Annotated[Dimension | None, Query(description="Only this dimension")] = None,
    active: Annotated[bool | None, Query(description="Active (true) or retired (false)")] = None,
) -> list[DataPointOut]:
    stmt = qs.data_point_query(dimension=str(dimension) if dimension else None, active=active)
    return [DataPointOut.model_validate(p) for p in session.scalars(stmt)]


@router.get("/data-points/{point_id}", response_model=DataPointOut, responses=ERRORS)
def get_data_point(point_id: int, session: SessionDep, _: Reader) -> DataPointOut:
    return DataPointOut.model_validate(qs.get_data_point(session, point_id))


@router.post("/data-points", response_model=DataPointOut, status_code=201, responses=ERRORS)
def create_data_point(body: DataPointCreateIn, session: SessionDep, admin: AdminUser):
    point = qs.create_data_point(session, body.code, body.values(), admin)
    session.commit()
    return _point_out(session, point.id)


@router.patch("/data-points/{point_id}", response_model=DataPointOut, responses=ERRORS)
def update_data_point(
    point_id: int, body: DataPointUpdateIn, session: SessionDep, admin: AdminUser
):
    point = qs.get_data_point(session, point_id)
    qs.update_data_point(session, point, body.changes(), admin)
    session.commit()
    return _point_out(session, point_id)


# --- answer options -----------------------------------------------------------------------
@router.post(
    "/data-points/{point_id}/options",
    response_model=AnswerOptionOut,
    status_code=201,
    responses=ERRORS,
    summary="Add an answer option",
)
def create_option(point_id: int, body: AnswerOptionCreateIn, session: SessionDep, admin: AdminUser):
    point = qs.get_data_point(session, point_id)
    option = qs.create_option(session, point, body.code, body.values(), admin)
    session.commit()
    return AnswerOptionOut.model_validate(option)


@router.patch("/options/{option_id}", response_model=AnswerOptionOut, responses=ERRORS)
def update_option(
    option_id: int, body: AnswerOptionUpdateIn, session: SessionDep, admin: AdminUser
):
    option = qs.get_option(session, option_id)
    qs.update_option(session, option, body.changes(), admin)
    session.commit()
    return AnswerOptionOut.model_validate(option)


# --- questions ----------------------------------------------------------------------------
@router.post(
    "/data-points/{point_id}/questions",
    response_model=QuestionOut,
    status_code=201,
    responses=ERRORS,
    summary="Add a question for a language and channel",
)
def create_question(point_id: int, body: QuestionCreateIn, session: SessionDep, admin: AdminUser):
    point = qs.get_data_point(session, point_id)
    question = qs.create_question(session, point, body.values(), admin)
    session.commit()
    return QuestionOut.model_validate(question)


@router.patch("/questions/{question_id}", response_model=QuestionOut, responses=ERRORS)
def update_question(
    question_id: int, body: QuestionUpdateIn, session: SessionDep, admin: AdminUser
) -> QuestionOut:
    question = qs.get_question(session, question_id)
    qs.update_question(session, question, body.changes(), admin)
    session.commit()
    return QuestionOut.model_validate(question)


# --- per-programme differences ------------------------------------------------------------
@router.get(
    "/programmes/{code}",
    response_model=list[EffectiveDataPointOut],
    responses=ERRORS,
    summary="What applies to one programme (defaults plus its differences)",
)
def programme_setup(code: CodePath, session: SessionDep, _: Reader):
    programme = qs.get_programme(session, code)
    return [EffectiveDataPointOut(**row) for row in qs.effective_setup(session, programme.code)]


@router.put(
    "/programmes/{code}/data-points/{point_id}",
    response_model=ProgrammeDataPointOut,
    responses=ERRORS,
    summary="Set a programme's difference for one data point",
)
def put_programme_data_point(
    code: CodePath, point_id: int, body: ProgrammeDataPointIn, session: SessionDep, admin: AdminUser
):
    point = qs.get_data_point(session, point_id)
    row = qs.put_override(session, code, point, body.model_dump(), admin)
    session.commit()
    return ProgrammeDataPointOut.model_validate(row)


@router.delete(
    "/programmes/{code}/data-points/{point_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=ERRORS,
    summary="Remove a programme's difference (back to the defaults)",
)
def delete_programme_data_point(
    code: CodePath, point_id: int, session: SessionDep, admin: AdminUser
):
    point = qs.get_data_point(session, point_id)
    qs.delete_override(session, code, point, admin)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- check --------------------------------------------------------------------------------
@router.get(
    "/check",
    response_model=SetupCheckOut,
    responses=ERRORS,
    summary="Check the setup (BANT points add up to 100, options exist)",
)
def check_setup(
    session: SessionDep,
    _: Reader,
    programme: Annotated[
        str | None, Query(min_length=1, max_length=50, description="Check for this programme")
    ] = None,
) -> SetupCheckOut:
    return SetupCheckOut(**qs.setup_problems(session, programme))
