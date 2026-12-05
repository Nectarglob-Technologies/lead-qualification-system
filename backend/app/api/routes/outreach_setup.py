"""Templates, cadences and campaigns, setup only (Step 10). Nothing is sent yet.

    GET/POST    /api/v1/templates      (?code ?channel ?language ?approval_status ?active)
    GET/PATCH   /api/v1/templates/{id}
    POST        /api/v1/templates/{id}/submit | approve | reject     approval status
    GET/POST    /api/v1/cadences
    GET/PATCH   /api/v1/cadences/{id}
    PUT         /api/v1/cadences/{id}/steps        replace all steps
    POST        /api/v1/cadences/{id}/make-default
    GET/POST    /api/v1/campaigns                  drafts only in this step
    GET/PATCH/DELETE /api/v1/campaigns/{id}
    GET    /api/v1/campaigns/{id}/detail        Step 22: counts, launch problems, enrolments
    POST   /api/v1/campaigns/{id}/launch        Step 22: start a draft (admins)
    POST   /api/v1/campaigns/{id}/pause         Step 22 (admins)
    POST   /api/v1/campaigns/{id}/resume        Step 22 (admins)

Reading: admins and managers. Changes: admins.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import PageDep, SessionDep, get_current_user, require_roles
from app.api.pagination import paginate
from app.api.schemas.common import ErrorResponse, Page
from app.api.schemas.outreach_setup import (
    ApprovalIn,
    CadenceCreateIn,
    CadenceOut,
    CadenceStepsIn,
    CadenceUpdateIn,
    CampaignCreateIn,
    CampaignDetailOut,
    CampaignOut,
    CampaignStatsOut,
    CampaignUpdateIn,
    EnrollmentOut,
    TemplateCreateIn,
    TemplateOut,
    TemplateUpdateIn,
)
from app.models import StaffUser
from app.models.enums import ApprovalStatus, CampaignStatus, OutboundChannel, StaffRole
from app.services import campaign_service
from app.services import outreach_setup_service as os_

router = APIRouter(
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
    409: {"model": ErrorResponse, "description": "Already exists, or not allowed in this state"},
}


# --- templates ----------------------------------------------------------------------------
@router.get("/templates", response_model=Page[TemplateOut], tags=["Templates"])
def list_templates(
    session: SessionDep,
    paging: PageDep,
    _: Reader,
    code: Annotated[str | None, Query(min_length=1, max_length=60)] = None,
    channel: OutboundChannel | None = None,
    language: Annotated[str | None, Query(min_length=2, max_length=8)] = None,
    approval_status: ApprovalStatus | None = None,
    active: bool | None = None,
) -> Page[TemplateOut]:
    stmt = os_.template_query(
        code=code,
        channel=str(channel) if channel else None,
        language=language,
        approval_status=str(approval_status) if approval_status else None,
        active=active,
    )
    return paginate(session, stmt, paging, TemplateOut)


@router.get(
    "/templates/{template_id}", response_model=TemplateOut, responses=ERRORS, tags=["Templates"]
)
def get_template(template_id: int, session: SessionDep, _: Reader) -> TemplateOut:
    return TemplateOut.model_validate(os_.get_template(session, template_id))


@router.post(
    "/templates",
    response_model=TemplateOut,
    status_code=201,
    responses=ERRORS,
    tags=["Templates"],
    summary="Create a template (starts as draft)",
)
def create_template(body: TemplateCreateIn, session: SessionDep, admin: AdminUser) -> TemplateOut:
    template = os_.create_template(session, body.values(), admin)
    session.commit()
    return TemplateOut.model_validate(template)


@router.patch(
    "/templates/{template_id}",
    response_model=TemplateOut,
    responses=ERRORS,
    tags=["Templates"],
    summary="Edit (new text on an approved template = draft again)",
)
def update_template(
    template_id: int, body: TemplateUpdateIn, session: SessionDep, admin: AdminUser
) -> TemplateOut:
    template = os_.get_template(session, template_id)
    os_.update_template(session, template, body.changes(), admin)
    session.commit()
    return TemplateOut.model_validate(template)


def _approval(action: str):
    def endpoint(
        template_id: int, session: SessionDep, admin: AdminUser, body: ApprovalIn | None = None
    ) -> TemplateOut:
        body = body or ApprovalIn()
        template = os_.get_template(session, template_id)
        os_.change_approval(
            session,
            template,
            action,
            admin,
            provider_template_name=body.provider_template_name,
            dlt_template_id=body.dlt_template_id,
            note=body.note,
        )
        session.commit()
        return TemplateOut.model_validate(template)

    endpoint.__name__ = f"{action}_template"
    return endpoint


for _action, _summary in (
    ("submit", "Mark as submitted to the provider"),
    ("approve", "Record the provider's approval (WhatsApp name / SMS DLT id)"),
    ("reject", "Record the provider's rejection"),
):
    router.add_api_route(
        f"/templates/{{template_id}}/{_action}",
        _approval(_action),
        methods=["POST"],
        response_model=TemplateOut,
        responses=ERRORS,
        tags=["Templates"],
        summary=_summary,
    )


# --- cadences -----------------------------------------------------------------------------
def _cadence_out(session, cadence_id: int) -> CadenceOut:
    cadence = os_.get_cadence(session, cadence_id)
    coverage = os_.template_coverage(session, cadence)
    out = CadenceOut.model_validate(cadence)
    out.steps = [
        step.model_copy(update={"template_languages": coverage.get(step.step_no, {})})
        for step in out.steps
    ]
    return out


@router.get("/cadences", response_model=list[CadenceOut], tags=["Cadences"])
def list_cadences(session: SessionDep, _: Reader, active: bool | None = None) -> list[CadenceOut]:
    return [_cadence_out(session, c.id) for c in session.scalars(os_.cadence_query(active=active))]


@router.get(
    "/cadences/{cadence_id}", response_model=CadenceOut, responses=ERRORS, tags=["Cadences"]
)
def get_cadence(cadence_id: int, session: SessionDep, _: Reader) -> CadenceOut:
    return _cadence_out(session, cadence_id)


@router.post(
    "/cadences",
    response_model=CadenceOut,
    status_code=201,
    responses=ERRORS,
    tags=["Cadences"],
    summary="Create a cadence (then add its steps)",
)
def create_cadence(body: CadenceCreateIn, session: SessionDep, admin: AdminUser) -> CadenceOut:
    cadence = os_.create_cadence(session, body.model_dump(), admin)
    session.commit()
    return _cadence_out(session, cadence.id)


@router.patch(
    "/cadences/{cadence_id}", response_model=CadenceOut, responses=ERRORS, tags=["Cadences"]
)
def update_cadence(
    cadence_id: int, body: CadenceUpdateIn, session: SessionDep, admin: AdminUser
) -> CadenceOut:
    os_.update_cadence(session, os_.get_cadence(session, cadence_id), body.changes(), admin)
    session.commit()
    return _cadence_out(session, cadence_id)


@router.put(
    "/cadences/{cadence_id}/steps",
    response_model=CadenceOut,
    responses=ERRORS,
    tags=["Cadences"],
    summary="Replace all steps (numbered in the order given)",
)
def replace_steps(
    cadence_id: int, body: CadenceStepsIn, session: SessionDep, admin: AdminUser
) -> CadenceOut:
    cadence = os_.get_cadence(session, cadence_id)
    os_.replace_steps(session, cadence, [s.values() for s in body.steps], admin)
    session.commit()
    return _cadence_out(session, cadence_id)


@router.post(
    "/cadences/{cadence_id}/make-default",
    response_model=CadenceOut,
    responses=ERRORS,
    tags=["Cadences"],
)
def make_default(cadence_id: int, session: SessionDep, admin: AdminUser) -> CadenceOut:
    os_.make_default(session, os_.get_cadence(session, cadence_id), admin)
    session.commit()
    return _cadence_out(session, cadence_id)


# --- campaigns ----------------------------------------------------------------------------
@router.get("/campaigns", response_model=Page[CampaignOut], tags=["Campaigns"])
def list_campaigns(
    session: SessionDep,
    paging: PageDep,
    _: Reader,
    status_: Annotated[CampaignStatus | None, Query(alias="status")] = None,
    cadence_id: int | None = None,
) -> Page[CampaignOut]:
    stmt = os_.campaign_query(status=str(status_) if status_ else None, cadence_id=cadence_id)
    return paginate(session, stmt, paging, CampaignOut)


@router.get(
    "/campaigns/{campaign_id}", response_model=CampaignOut, responses=ERRORS, tags=["Campaigns"]
)
def get_campaign(campaign_id: int, session: SessionDep, _: Reader) -> CampaignOut:
    return CampaignOut.model_validate(os_.get_campaign(session, campaign_id))


@router.post(
    "/campaigns",
    response_model=CampaignOut,
    status_code=201,
    responses=ERRORS,
    tags=["Campaigns"],
    summary="Create a draft campaign (launching is Step 22)",
)
def create_campaign(body: CampaignCreateIn, session: SessionDep, admin: AdminUser) -> CampaignOut:
    campaign = os_.create_campaign(session, body.values(), admin)
    session.commit()
    return CampaignOut.model_validate(campaign)


@router.patch(
    "/campaigns/{campaign_id}", response_model=CampaignOut, responses=ERRORS, tags=["Campaigns"]
)
def update_campaign(
    campaign_id: int, body: CampaignUpdateIn, session: SessionDep, admin: AdminUser
) -> CampaignOut:
    campaign = os_.get_campaign(session, campaign_id)
    os_.update_campaign(session, campaign, body.changes(), admin)
    session.commit()
    return CampaignOut.model_validate(campaign)


@router.delete(
    "/campaigns/{campaign_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=ERRORS,
    tags=["Campaigns"],
)
def delete_campaign(campaign_id: int, session: SessionDep, admin: AdminUser) -> Response:
    os_.delete_campaign(session, os_.get_campaign(session, campaign_id), admin)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Step 22: running campaigns ------------------------------------------------------------
def _detail(session, campaign) -> CampaignDetailOut:
    rows = campaign_service.enrollments(session, campaign)
    return CampaignDetailOut(
        campaign=CampaignOut.model_validate(campaign),
        stats=CampaignStatsOut(**campaign_service.stats(session, campaign)),
        launch_problems=(
            campaign_service.launch_problems(session, campaign)
            if campaign.status == CampaignStatus.DRAFT
            else []
        ),
        enrollments=[
            EnrollmentOut(
                id=e.id,
                lead_id=e.lead_id,
                lead_name=name,
                lead_tier=tier,
                current_step=e.current_step,
                status=e.status,
                stop_reason=e.stop_reason,
                enrolled_at=e.enrolled_at,
                next_step_at=e.next_step_at,
                completed_at=e.completed_at,
            )
            for e, name, tier in rows
        ],
    )


@router.get(
    "/campaigns/{campaign_id}/detail",
    response_model=CampaignDetailOut,
    responses=ERRORS,
    tags=["Campaigns"],
    summary="Counts, what blocks the launch, and the latest enrolments",
)
def campaign_detail(campaign_id: int, session: SessionDep, _: Reader) -> CampaignDetailOut:
    return _detail(session, os_.get_campaign(session, campaign_id))


def _change(action, campaign_id: int, session, admin) -> CampaignDetailOut:
    campaign = os_.get_campaign(session, campaign_id)
    action(session, campaign, admin)
    session.commit()
    return _detail(session, campaign)


@router.post(
    "/campaigns/{campaign_id}/launch",
    response_model=CampaignDetailOut,
    responses=ERRORS,
    tags=["Campaigns"],
    summary="Launch a draft campaign (the campaign job contacts leads from the next minute)",
)
def launch_campaign(campaign_id: int, session: SessionDep, admin: AdminUser) -> CampaignDetailOut:
    return _change(campaign_service.launch, campaign_id, session, admin)


@router.post(
    "/campaigns/{campaign_id}/pause",
    response_model=CampaignDetailOut,
    responses=ERRORS,
    tags=["Campaigns"],
)
def pause_campaign(campaign_id: int, session: SessionDep, admin: AdminUser) -> CampaignDetailOut:
    return _change(campaign_service.pause, campaign_id, session, admin)


@router.post(
    "/campaigns/{campaign_id}/resume",
    response_model=CampaignDetailOut,
    responses=ERRORS,
    tags=["Campaigns"],
)
def resume_campaign(campaign_id: int, session: SessionDep, admin: AdminUser) -> CampaignDetailOut:
    return _change(campaign_service.resume, campaign_id, session, admin)
