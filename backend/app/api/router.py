"""All versioned feature endpoints, under /api/v1. New areas are added here."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import (
    ai,
    auth,
    console,
    conversations,
    counsellor,
    eligibility,
    email,
    imports,
    intakes,
    jobs,
    knowledge,
    leads,
    offers,
    outreach_setup,
    programmes,
    qualification,
    reports,
    scoring,
    staff,
    suppression,
    whatsapp,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(programmes.router)
api_router.include_router(ai.router)
api_router.include_router(staff.router)
api_router.include_router(intakes.router)
api_router.include_router(offers.router)
api_router.include_router(qualification.router)
api_router.include_router(scoring.router)
api_router.include_router(outreach_setup.router)
api_router.include_router(imports.router)
api_router.include_router(leads.router)
api_router.include_router(suppression.router)
api_router.include_router(knowledge.router)
api_router.include_router(eligibility.router)
api_router.include_router(conversations.router)
api_router.include_router(console.router)
api_router.include_router(whatsapp.router)
api_router.include_router(email.router)
api_router.include_router(jobs.router)
api_router.include_router(counsellor.router)
api_router.include_router(reports.router)
