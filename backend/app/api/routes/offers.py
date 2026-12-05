"""Offers (Step 7): scholarships and early-bird discounts the agent may mention.

    GET   /api/v1/offers           paged (?programme ?current ?active ?include_general)
    GET   /api/v1/offers/{id}
    POST  /api/v1/offers           create (no programme = all programmes)      admin
    PATCH /api/v1/offers/{id}      change, or deactivate with {"is_active": false}   admin

Reading needs a login (any role). "current" means active and valid today (India date).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import PageDep, SessionDep, get_current_user, require_roles
from app.api.pagination import paginate
from app.api.schemas.catalogue import OfferCreateIn, OfferOut, OfferUpdateIn
from app.api.schemas.common import ErrorResponse, Page
from app.models import StaffUser
from app.models.enums import StaffRole
from app.services import catalogue_service as cat

router = APIRouter(
    prefix="/offers",
    tags=["Offers"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"model": ErrorResponse, "description": "Not logged in"}},
)
AdminUser = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]
ERRORS = {
    403: {"model": ErrorResponse, "description": "Admins only"},
    404: {"model": ErrorResponse, "description": "Offer not found"},
    409: {"model": ErrorResponse, "description": "Offer code already exists"},
}


@router.get("", response_model=Page[OfferOut], summary="List offers (paged)")
def list_offers(
    session: SessionDep,
    paging: PageDep,
    programme: Annotated[
        str | None, Query(min_length=1, max_length=50, description="For this programme")
    ] = None,
    current: Annotated[
        bool, Query(description="Only offers valid today (active and inside their dates)")
    ] = False,
    active: Annotated[bool | None, Query(description="Active (true) or not (false)")] = None,
    include_general: Annotated[
        bool, Query(description="With ?programme: also offers for all programmes")
    ] = True,
) -> Page[OfferOut]:
    stmt = cat.offer_query(
        programme=programme,
        current_on=cat.today_in_india() if current else None,
        active=active,
        include_general=include_general,
    )
    return paginate(session, stmt, paging, OfferOut)


@router.get("/{offer_id}", response_model=OfferOut, responses=ERRORS, summary="Get one offer")
def get_offer(offer_id: int, session: SessionDep) -> OfferOut:
    return OfferOut.model_validate(cat.get_offer(session, offer_id))


@router.post(
    "",
    response_model=OfferOut,
    status_code=status.HTTP_201_CREATED,
    responses=ERRORS,
    summary="Create an offer",
)
def create_offer(body: OfferCreateIn, session: SessionDep, admin: AdminUser) -> OfferOut:
    offer = cat.create_offer(session, body.code, body.values(), admin)
    session.commit()
    return OfferOut.model_validate(offer)


@router.patch(
    "/{offer_id}", response_model=OfferOut, responses=ERRORS, summary="Edit or deactivate an offer"
)
def update_offer(
    offer_id: int, body: OfferUpdateIn, session: SessionDep, admin: AdminUser
) -> OfferOut:
    offer = cat.get_offer(session, offer_id)
    cat.update_offer(session, offer, body.changes(), admin)
    session.commit()
    return OfferOut.model_validate(offer)
