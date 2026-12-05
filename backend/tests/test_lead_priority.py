"""Outreach priority and history summary (Steps 13-14) on the walkthrough leads, no database.

Walkthrough (section 6): Priya 40 + 25 + 25 + 10 = 100, Rahul 25 + 15 + 10 = 50,
Mohit 10 + 5 + 15 = 30, Ankita excluded.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("pgvector")

from app.services import crm_analysis, outreach_priority  # noqa: E402

TODAY = date(2026, 11, 21)
MOBILE = NS(phone_valid=True, phone_line_type="mobile", email_valid=False)


def entry(day, disposition=None, notes=None, **raw):
    when = datetime.fromisoformat(day).replace(tzinfo=UTC) if day else None
    return NS(id=1, occurred_at=when, disposition=disposition, notes=notes, raw=raw, extracted=None)


def lead(enquiry, source, *history, course="Online MBA"):
    return NS(
        enquiry_date=enquiry,
        lead_source=source,
        source_campaign=None,
        course_enquired=course,
        crm_history=list(history),
    )


def run(item, check=MOBILE):
    summary = crm_analysis.summarise(item, TODAY)
    total, breakdown = outreach_priority.compute(item, summary, check, TODAY)
    return summary, total, breakdown


def test_priya_100():
    priya = lead(
        date(2026, 9, 20),
        "Website brochure",
        entry("2026-09-25", "Call back later", "comparing with NMIMS, call after 20 Oct"),
    )
    summary, total, breakdown = run(priya)
    assert total == 100
    assert [breakdown[k]["points"] for k in ("recency", "source", "disposition", "notes")] == [
        40,
        25,
        25,
        10,
    ]
    assert breakdown["opening"].startswith("send a comparison")
    assert breakdown["first_channel"] == "whatsapp"


def test_rahul_50():
    rahul = lead(date(2026, 3, 21), "Facebook ad", entry("2026-03-28", "No answer x2"))
    summary, total, _ = run(rahul)
    assert total == 50 and summary.group == "unreachable" and not summary.skip_calls


def test_mohit_30_with_answers_from_the_note():
    mohit = lead(
        date(2025, 7, 15),
        "Shiksha bulk lead",
        entry("2025-07-20", "Fees too high", "father decides, budget below 1L"),
        course="PGDM",
    )
    summary, total, breakdown = run(mohit)
    assert total == 30
    assert summary.signals.decision_maker == "parents" and summary.signals.budget_inr == 100000
    assert breakdown["opening"] == "open with EMI or scholarship"


@pytest.mark.parametrize(
    ("history", "reason"),
    [
        ([entry("2026-06-10", "Joined another institute")], "joined_elsewhere"),
        ([entry(None, None, "Admission done", crm_status="Enrolled")], "enrolled"),
        ([entry("2026-10-01", "NI")], "not_interested"),
        ([entry("2026-02-01", "Call back later", "Said don't call again")], "opted_out"),
        ([entry("2026-02-01", "Wrong number")], "wrong_number"),
        ([entry("2026-02-01", "DND"), entry("2026-03-01", "Call back later")], "opted_out"),
    ],
)
def test_exclusions_from_the_crm(history, reason):
    summary, _, _ = run(lead(date(2026, 1, 1), "Website", *history))
    assert summary.exclude == reason


def test_old_refusal_is_contacted_again():
    summary, _, _ = run(lead(date(2024, 1, 1), "Website", entry("2024-02-01", "Not interested")))
    assert summary.exclude is None


def test_three_unanswered_calls_skip_calls():
    history = [entry("2026-01-05", "RNR"), entry("2026-01-08", "RNR x2")]
    summary, _, breakdown = run(lead(date(2026, 1, 1), "Instagram", *history))
    assert summary.no_answer_total == 3 and summary.skip_calls and breakdown["skip_calls"]


def test_callback_date_is_kept():
    item = lead(
        date(2026, 10, 30),
        "Referral",
        entry("2026-11-19", "Interested", "", next_callback="2026-11-22"),
    )
    summary, _, _ = run(item)
    assert summary.next_callback == date(2026, 11, 22)


@pytest.mark.parametrize(
    ("source", "group"),
    [
        ("Website brochure", "high"),
        ("Walk-in", "high"),
        ("Google Ads", "ads"),
        ("Facebook ad", "ads"),
        ("Shiksha", "bulk"),
        ("Collegedunia", "bulk"),
        ("Newspaper", None),
    ],
)
def test_source_groups(source, group):
    assert outreach_priority.source_group(source) == group


def test_first_channel():
    email_only = NS(phone_valid=False, phone_line_type=None, email_valid=True)
    landline = NS(phone_valid=True, phone_line_type="landline", email_valid=False)
    assert outreach_priority.first_channel(MOBILE, False) == "whatsapp"
    assert outreach_priority.first_channel(email_only, False) == "email"
    assert outreach_priority.first_channel(landline, False) == "voice"
    assert outreach_priority.first_channel(landline, True) is None
