"""Eligibility (Step 16): can this student join this programme, and if not, which one.

    POST /api/v1/leads/{id}/eligibility/check    check (and keep the results)
    GET  /api/v1/leads/{id}/eligibility          current result per programme
    POST /api/v1/leads/{id}/eligibility/review   a person decides a case
    POST /api/v1/eligibility/check               "what if" with typed-in answers (nothing saved)
    POST /api/v1/eligibility/recheck             check every affected lead again after a rule
                                                 change (admins and managers)

Rules come from each programme's eligibility settings (PUT /programmes/{code}/eligibility).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import SessionDep, get_current_user, require_roles
from app.api.schemas.common import ErrorResponse
from app.api.schemas.eligibility import (
    CheckIn,
    DecisionOut,
    EligibilityResultOut,
    LeadEligibilityOut,
    ProfileOut,
    RecheckIn,
    RecheckOut,
    ReviewIn,
    WhatIfIn,
    WhatIfOut,
)
from app.models import StaffUser
from app.models.enums import StaffRole
from app.services import eligibility as E
from app.services import eligibility_service as service

router = APIRouter(
    tags=["Eligibility"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        404: {"model": ErrorResponse, "description": "Lead or programme not found"},
    },
)
Staff = Annotated[StaffUser, Depends(get_current_user)]
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]


def decision_out(item: service.ProgrammeDecision) -> DecisionOut:
    decision, info = item.decision, item.programme
    return DecisionOut(
        programme_code=info.code,
        programme_name=info.name,
        university=info.university,
        status=decision.status,
        summary=decision.summary(),
        checks=[check.as_dict() for check in decision.checks],
        missing=decision.missing,
        unverified=decision.unverified,
        counsellor_decision=item.counsellor_decision.status if item.counsellor_decision else None,
    )


def profile_out(profile: E.Profile) -> ProfileOut:
    return ProfileOut(
        qualification=profile.qualification,
        graduation_pct=profile.graduation_pct,
        work_experience_years=profile.work_experience_years,
        age=profile.age,
        final_year=profile.final_year,
        unconfirmed=sorted(profile.unconfirmed),
    )


@router.post(
    "/leads/{lead_id}/eligibility/check",
    response_model=LeadEligibilityOut,
    summary="Check a lead against its programme (or all programmes) and keep the results",
)
def check_lead(lead_id: uuid.UUID, body: CheckIn, session: SessionDep, user: Staff):
    result = service.check_lead(
        session,
        lead_id,
        programme_code=body.programme_code,
        all_programmes=body.all_programmes,
        actor=user,
    )
    session.commit()
    return LeadEligibilityOut(
        lead_id=result.lead_id,
        outcome=result.outcome,
        route_to=result.route_to,
        profile=profile_out(result.profile),
        enquired=decision_out(result.enquired) if result.enquired else None,
        alternatives=[decision_out(item) for item in result.alternatives],
        checked=[decision_out(item) for item in result.checked],
        saved=result.saved,
    )


@router.get(
    "/leads/{lead_id}/eligibility",
    response_model=list[EligibilityResultOut],
    summary="Current eligibility result per programme",
)
def current(lead_id: uuid.UUID, session: SessionDep, _: Staff):
    service.get_lead(session, lead_id)
    return service.current_results(session, lead_id)


@router.post(
    "/leads/{lead_id}/eligibility/review",
    response_model=EligibilityResultOut,
    status_code=201,
    summary="A person decides (e.g. a needs-review case); this stays the current result",
)
def review(lead_id: uuid.UUID, body: ReviewIn, session: SessionDep, user: Staff):
    row = service.review(session, lead_id, body.programme_code, body.status, body.note, actor=user)
    session.commit()
    return row


@router.post(
    "/eligibility/check",
    response_model=WhatIfOut,
    summary="What if: check typed-in answers against one or all programmes (nothing saved)",
)
def what_if(body: WhatIfIn, session: SessionDep, _: Staff):
    p = body.profile
    profile = E.Profile(
        qualification=p.qualification,
        graduation_pct=p.graduation_pct,
        work_experience_years=p.work_experience_years,
        age=p.age,
        final_year=p.final_year,
        reserved_category=p.reserved_category,
    )
    decisions, alternatives = service.what_if(session, profile, body.programme_code)
    return WhatIfOut(
        decisions=[decision_out(item) for item in decisions],
        alternatives=[decision_out(item) for item in alternatives],
    )


@router.post(
    "/eligibility/recheck",
    response_model=RecheckOut,
    responses={403: {"model": ErrorResponse, "description": "Admins and managers only"}},
    summary="Check every affected lead again after a programme's rules changed",
)
def recheck(body: RecheckIn, session: SessionDep, operator: Operator):
    result = service.recheck_programme(session, body.programme_code, actor=operator)
    session.commit()
    return RecheckOut(**result)
