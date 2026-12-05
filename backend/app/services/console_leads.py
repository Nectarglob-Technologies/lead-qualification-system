"""Test leads made by the test console (Step 18): how to recognise them.

A test lead is a copy of a lead (or a blank lead) made only for trying the agent in the
browser. It has no phone and no email, so nothing about it can ever reach a real student
or the suppression list. It is hidden from the regular lead screens and only shown in the
test console.

    crm_lead_id   CONSOLE-<template CRM id or BLANK>-<time>-<random>
    lead_source   test_console
    raw_import    {"test_console": {template, options}}   (how to make a fresh copy)
"""

from __future__ import annotations

from sqlalchemy import or_

from app.models import Lead

TEST_SOURCE = "test_console"
TEST_PREFIX = "CONSOLE-"
RESET_REASON = "test_console_reset"


def is_test(lead: Lead | None) -> bool:
    return (
        lead is not None
        and lead.lead_source == TEST_SOURCE
        and (lead.crm_lead_id or "").startswith(TEST_PREFIX)
    )


def real_leads():
    """SQL condition: not a test-console lead (for the regular lead screens)."""
    return or_(Lead.lead_source.is_(None), Lead.lead_source != TEST_SOURCE)


def console_leads_only():
    """SQL condition: test-console leads only."""
    return Lead.lead_source == TEST_SOURCE
