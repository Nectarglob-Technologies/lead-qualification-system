"""Scoring rules and versions (Step 9).

    GET    /api/v1/scoring/configs                     versions (?programme ?default_only ?status)
    GET    /api/v1/scoring/configs/active              the version in use (?programme)
    GET    /api/v1/scoring/configs/{id}                one version with its rules
    POST   /api/v1/scoring/configs                     new draft (copy_from to start from one) admin
    PATCH  /api/v1/scoring/configs/{id}                change a draft                         admin
    DELETE /api/v1/scoring/configs/{id}                delete an unused draft                 admin
    POST   /api/v1/scoring/configs/{id}/validate       check without activating               admin
    POST   /api/v1/scoring/configs/{id}/activate       activate a draft, or a retired version admin
    POST   /api/v1/scoring/rollback                    back to the previous version           admin
    POST/PATCH/DELETE .../{id}/engagement-rules[/{rule_id}]     rules of a draft            admin
    POST/PATCH/DELETE .../{id}/override-rules[/{rule_id}]                                   admin
    POST   /api/v1/scoring/rescore                     score every lead again (Step 20)      admin

Reading: admins and managers. Changes: admins. Active and retired versions never change.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import SessionDep, get_current_user, require_roles
from app.api.schemas.common import ErrorResponse
from app.api.schemas.scoring import (
    EngagementRuleIn,
    EngagementRuleOut,
    EngagementRuleUpdateIn,
    LeadScoreOut,
    OverrideRuleIn,
    OverrideRuleOut,
    OverrideRuleUpdateIn,
    RescoreIn,
    RescoreOut,
    RollbackIn,
    ScoreNowOut,
    ScoringConfigOut,
    ScoringConfigSummary,
    ScoringDraftIn,
    ScoringDraftUpdateIn,
    ValidationOut,
)
from app.core.errors import NotFoundError
from app.models import StaffUser
from app.models.enums import ConfigStatus, StaffRole
from app.services import scoring_config_service as sc
from app.services import scoring_service

router = APIRouter(
    prefix="/scoring",
    tags=["Scoring versions"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Your role does not allow this"},
    },
)
Reader = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
AdminUser = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]
ERRORS = {
    400: {"model": ErrorResponse, "description": "A rule is not met"},
    404: {"model": ErrorResponse, "description": "Not found"},
    409: {"model": ErrorResponse, "description": "Not a draft, or already exists"},
}


def _out(session, config_id: int) -> ScoringConfigOut:
    return ScoringConfigOut.model_validate(sc.get_config(session, config_id))


@router.get("/configs", response_model=list[ScoringConfigSummary], summary="List versions")
def list_configs(
    session: SessionDep,
    _: Reader,
    programme: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    default_only: Annotated[bool, Query(description="Only the all-programmes versions")] = False,
    status_: Annotated[ConfigStatus | None, Query(alias="status")] = None,
) -> list[ScoringConfigSummary]:
    stmt = sc.config_query(
        programme=programme, status=str(status_) if status_ else None, default_only=default_only
    )
    return [ScoringConfigSummary.model_validate(c) for c in session.scalars(stmt)]


@router.get(
    "/configs/active",
    response_model=ScoringConfigOut,
    responses=ERRORS,
    summary="The version in use (the programme's own, else the default)",
)
def active_config(
    session: SessionDep,
    _: Reader,
    programme: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
) -> ScoringConfigOut:
    config = sc.active_config(session, programme.strip().upper()) if programme else None
    config = config or sc.active_config(session, None)
    if config is None:
        raise NotFoundError("No active scoring version.")
    return _out(session, config.id)


@router.get("/configs/{config_id}", response_model=ScoringConfigOut, responses=ERRORS)
def get_config(config_id: int, session: SessionDep, _: Reader) -> ScoringConfigOut:
    return _out(session, config_id)


@router.post(
    "/configs",
    response_model=ScoringConfigOut,
    status_code=201,
    responses=ERRORS,
    summary="Create a draft version",
)
def create_draft(body: ScoringDraftIn, session: SessionDep, admin: AdminUser) -> ScoringConfigOut:
    config = sc.create_draft(
        session,
        programme_code=body.programme_code,
        version_label=body.version_label,
        copy_from=body.copy_from,
        values=body.values(),
        actor=admin,
    )
    session.commit()
    return _out(session, config.id)


@router.patch("/configs/{config_id}", response_model=ScoringConfigOut, responses=ERRORS)
def update_draft(
    config_id: int, body: ScoringDraftUpdateIn, session: SessionDep, admin: AdminUser
) -> ScoringConfigOut:
    config = sc.get_config(session, config_id)
    sc.update_draft(session, config, body.changes(), admin)
    session.commit()
    return _out(session, config_id)


@router.delete("/configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT, responses=ERRORS)
def delete_draft(config_id: int, session: SessionDep, admin: AdminUser) -> Response:
    sc.delete_draft(session, sc.get_config(session, config_id), admin)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/configs/{config_id}/validate", response_model=ValidationOut, responses=ERRORS)
def validate_config(config_id: int, session: SessionDep, _: AdminUser) -> ValidationOut:
    return ValidationOut(**sc.validate(session, sc.get_config(session, config_id)))


@router.post(
    "/configs/{config_id}/activate",
    response_model=ScoringConfigOut,
    responses=ERRORS,
    summary="Activate (retires the version in use); a retired version = roll back to it",
)
def activate(config_id: int, session: SessionDep, admin: AdminUser) -> ScoringConfigOut:
    config = sc.activate(session, sc.get_config(session, config_id), admin)
    session.commit()
    return _out(session, config.id)


@router.post(
    "/rollback",
    response_model=ScoringConfigOut,
    responses=ERRORS,
    summary="Go back to the version used before the current one",
)
def rollback(session: SessionDep, admin: AdminUser, body: RollbackIn | None = None):
    config = sc.rollback(session, body.programme_code if body else None, admin)
    session.commit()
    return _out(session, config.id)


# --- rules of a draft ---------------------------------------------------------------------
@router.post(
    "/configs/{config_id}/engagement-rules",
    response_model=EngagementRuleOut,
    status_code=201,
    responses=ERRORS,
)
def add_engagement_rule(
    config_id: int, body: EngagementRuleIn, session: SessionDep, admin: AdminUser
):
    config = sc.get_config(session, config_id)
    rule = sc.add_rule(session, config, "engagement", body.code, body.values(), admin)
    session.commit()
    return EngagementRuleOut.model_validate(rule)


@router.patch(
    "/configs/{config_id}/engagement-rules/{rule_id}",
    response_model=EngagementRuleOut,
    responses=ERRORS,
)
def update_engagement_rule(
    config_id: int,
    rule_id: int,
    body: EngagementRuleUpdateIn,
    session: SessionDep,
    admin: AdminUser,
):
    config = sc.get_config(session, config_id)
    rule = sc.update_rule(
        session,
        config,
        "engagement",
        sc.get_rule(config, "engagement", rule_id),
        body.changes(),
        admin,
    )
    session.commit()
    return EngagementRuleOut.model_validate(rule)


@router.delete(
    "/configs/{config_id}/engagement-rules/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=ERRORS,
)
def delete_engagement_rule(config_id: int, rule_id: int, session: SessionDep, admin: AdminUser):
    config = sc.get_config(session, config_id)
    sc.delete_rule(session, config, "engagement", sc.get_rule(config, "engagement", rule_id), admin)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/configs/{config_id}/override-rules",
    response_model=OverrideRuleOut,
    status_code=201,
    responses=ERRORS,
)
def add_override_rule(config_id: int, body: OverrideRuleIn, session: SessionDep, admin: AdminUser):
    config = sc.get_config(session, config_id)
    rule = sc.add_rule(session, config, "override", body.code, body.values(), admin)
    session.commit()
    return OverrideRuleOut.model_validate(rule)


@router.patch(
    "/configs/{config_id}/override-rules/{rule_id}",
    response_model=OverrideRuleOut,
    responses=ERRORS,
)
def update_override_rule(
    config_id: int,
    rule_id: int,
    body: OverrideRuleUpdateIn,
    session: SessionDep,
    admin: AdminUser,
):
    config = sc.get_config(session, config_id)
    rule = sc.update_rule(
        session, config, "override", sc.get_rule(config, "override", rule_id), body.changes(), admin
    )
    session.commit()
    return OverrideRuleOut.model_validate(rule)


@router.delete(
    "/configs/{config_id}/override-rules/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=ERRORS,
)
def delete_override_rule(config_id: int, rule_id: int, session: SessionDep, admin: AdminUser):
    config = sc.get_config(session, config_id)
    sc.delete_rule(session, config, "override", sc.get_rule(config, "override", rule_id), admin)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------------------
# Step 20: lead scores (also used by the leads and console routes)
# ---------------------------------------------------------------------------------------
def score_row_out(row) -> LeadScoreOut:
    out = LeadScoreOut.model_validate(row)
    out.version_label = row.config.version_label if row.config is not None else None
    return out


def score_now_out(outcome: scoring_service.Outcome) -> ScoreNowOut:
    lead = outcome.lead
    version = outcome.config
    return ScoreNowOut(
        saved=outcome.saved,
        current_score=float(lead.current_score) if lead.current_score is not None else None,
        current_tier=lead.current_tier,
        version=version.version_label if version else None,
        reason=outcome.reason,
        breakdown=outcome.result.breakdown(scoring_service.version_of(version))
        if outcome.result is not None and version is not None
        else None,
        row=score_row_out(outcome.row) if outcome.row is not None else None,
    )


@router.post(
    "/rescore",
    response_model=RescoreOut,
    summary="Score every lead again with the active versions (after activating a version)",
)
def rescore(session: SessionDep, admin: AdminUser, body: RescoreIn | None = None) -> RescoreOut:
    body = body or RescoreIn()
    result = scoring_service.rescore_all(session, actor=admin, programme_code=body.programme_code)
    session.commit()
    return RescoreOut(**result)
