"""Writing through the models works, links resolve, and database rules still protect us.

Everything here runs inside a transaction that is rolled back: nothing stays in the database.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from app.models import (  # noqa: E402
    Assignment,
    ConsentRecord,
    DataPoint,
    Lead,
    Programme,
    ProgrammeEligibilityRule,
    QualificationAnswer,
    ScoreHistory,
    ScoringConfig,
    StaffUser,
)
from app.models.enums import (  # noqa: E402
    AnswerSource,
    ConfigStatus,
    ConsentChannel,
    ConsentStatus,
    LeadStatus,
    LeadTier,
    ScoreTrigger,
    StaffRole,
)

pytestmark = pytest.mark.integration


def new_staff(session) -> StaffUser:
    staff = StaffUser(
        full_name="Test Counsellor",
        email=f"test-{uuid.uuid4().hex[:8]}@example.com",
        role=StaffRole.COUNSELLOR,
        languages=["en", "hi"],
    )
    session.add(staff)
    session.flush()
    return staff


def test_create_lead_with_related_records(db_session):
    staff = new_staff(db_session)
    fee_fit = db_session.scalars(select(DataPoint).where(DataPoint.code == "fee_fit")).one()
    emi = next(o for o in fee_fit.answer_options if o.code == "emi")
    config = db_session.scalars(
        select(ScoringConfig).where(ScoringConfig.status == ConfigStatus.ACTIVE)
    ).first()

    lead = Lead(
        full_name="Rahul Sharma",
        first_name="Rahul",
        phone_e164="+919876543210",
        email="Rahul.Sharma@Example.com",
        lead_source="facebook",
        course_enquired="online mba",
        status=LeadStatus.QUALIFIED,
        current_tier=LeadTier.HOT,
        current_score=Decimal("100"),
        assigned_staff=staff,
        raw_import={"Name": "Rahul Sharma", "Course": "online mba"},
    )
    lead.consents.append(
        ConsentRecord(
            channel=ConsentChannel.WHATSAPP, status=ConsentStatus.GRANTED, source="enquiry_form"
        )
    )
    lead.answers.append(
        QualificationAnswer(
            data_point_id=fee_fit.id,
            answer_option_id=emi.id,
            source=AnswerSource.CONVERSATION,
            confidence=Decimal("0.95"),
        )
    )
    lead.score_history.append(
        ScoreHistory(
            config_id=config.id,
            trigger=ScoreTrigger.ANSWER,
            budget_score=Decimal("85"),
            final_score=Decimal("100"),
            tier_final=LeadTier.HOT,
            breakdown={"budget": {"B1": 60, "B2": 25}},
            reason="Confirmed EMI is fine",
        )
    )
    db_session.add(lead)
    db_session.flush()

    # Values filled in by the database
    assert isinstance(lead.id, uuid.UUID)
    db_session.refresh(lead)
    assert lead.created_at is not None and lead.created_at.tzinfo is not None
    assert lead.do_not_contact is False  # server default

    # Read back in a fresh query and follow the links
    db_session.expire_all()
    loaded = db_session.get(Lead, lead.id)
    assert loaded.assigned_staff.full_name == "Test Counsellor"
    assert loaded.consents[0].channel == "whatsapp"
    assert loaded.answers[0].answer_option.code == "emi"
    assert loaded.answers[0].data_point.code == "fee_fit"
    assert loaded.score_history[0].config.version_label == config.version_label
    assert loaded.score_history[0].breakdown["budget"]["B1"] == 60
    assert loaded.status == LeadStatus.QUALIFIED


def test_enum_members_are_stored_as_values(db_session):
    lead = Lead(full_name="Enum Check", status=LeadStatus.IN_OUTREACH)
    db_session.add(lead)
    db_session.flush()
    stored = db_session.execute(
        text("SELECT status FROM lq.lead WHERE id = :id"), {"id": lead.id}
    ).scalar_one()
    assert stored == "in_outreach"


def test_email_is_case_insensitive(db_session):
    db_session.add(Lead(full_name="Case Test", email="Priya.K@Example.com"))
    db_session.flush()
    found = db_session.scalars(select(Lead).where(Lead.email == "priya.k@example.com")).first()
    assert found is not None


def test_programme_with_eligibility_rule(db_session):
    code = f"TEST-{uuid.uuid4().hex[:6].upper()}"
    programme = Programme(code=code, name="Test MBA", aliases=["test mba"])
    programme.eligibility_rule = ProgrammeEligibilityRule(
        min_qualification="graduate", min_graduation_pct=Decimal("50")
    )
    db_session.add(programme)
    db_session.flush()
    db_session.expire_all()
    assert db_session.get(Programme, code).eligibility_rule.min_graduation_pct == 50


def test_failed_block_saves_nothing(db_session):
    """All-or-nothing: an error inside a unit of work undoes everything in it."""
    with pytest.raises(RuntimeError), db_session.begin_nested():
        db_session.add(Lead(full_name="Should Not Exist", crm_lead_id="ROLLBACK-TEST"))
        db_session.flush()
        raise RuntimeError("simulated failure halfway")
    assert (
        db_session.scalars(select(Lead).where(Lead.crm_lead_id == "ROLLBACK-TEST")).first() is None
    )


def test_database_rejects_weights_not_adding_up_to_100(db_session):
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            ScoringConfig(
                version_label=f"bad-{uuid.uuid4().hex[:6]}",
                weight_budget=Decimal("0.3"),
                weight_authority=Decimal("0.3"),
                weight_need=Decimal("0.3"),
                weight_timeline=Decimal("0.3"),
            )
        )
        db_session.flush()


def test_database_rejects_unknown_status(db_session):
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(Lead(full_name="Bad Status", status="maybe_later"))
        db_session.flush()


def test_only_one_active_assignment_per_lead(db_session):
    staff = new_staff(db_session)
    lead = Lead(full_name="Assignment Test")
    db_session.add(lead)
    db_session.flush()
    db_session.add(Assignment(lead_id=lead.id, staff_id=staff.id))
    db_session.flush()
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(Assignment(lead_id=lead.id, staff_id=staff.id))
        db_session.flush()
