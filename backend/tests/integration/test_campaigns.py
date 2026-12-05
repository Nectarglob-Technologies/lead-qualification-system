"""Step 22 against your real database (rolled back): campaigns move leads through a cadence.

Each test uses its own lead source, so the campaign only ever matches the test's own leads.
Nothing is sent: WhatsApp templates are only queued (the WhatsApp job sends them).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import select  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.core.errors import BadRequestError  # noqa: E402
from app.models import (  # noqa: E402
    AuditLog,
    Cadence,
    CadenceStep,
    Campaign,
    CampaignEnrollment,
    ConsentRecord,
    Lead,
    Message,
    MessageTemplate,
    Touchpoint,
)
from app.services import campaign_service, conversation_service  # noqa: E402

pytestmark = pytest.mark.integration
SETTINGS = Settings(_env_file=None, app_env="test", ai_provider="fake", whatsapp_enabled=True)
NOON = datetime(2026, 11, 27, 6, 30, tzinfo=UTC)  # 12:00 IST


def _template(db_session, code, channel="whatsapp", approved=True):
    template = MessageTemplate(
        code=code,
        channel=channel,
        language="en",
        subject="Your {{programme}} enquiry" if channel == "email" else None,
        body="Hi {{first_name}}, still interested in {{programme}}?",
        variables=["first_name", "programme"],
        provider_template_name=f"meta_{code}" if channel == "whatsapp" else None,
        approval_status="approved" if approved else "draft",
        is_active=True,
    )
    db_session.add(template)
    db_session.flush()
    return template


def _world(db_session, *, steps=(("whatsapp", 0), ("email", 1)), approved=True, **campaign):
    tag = uuid.uuid4().hex[:8]
    cadence = Cadence(name=f"Test cadence {tag}", is_active=True)
    db_session.add(cadence)
    db_session.flush()
    codes = {}
    for number, (channel, day) in enumerate(steps, 1):
        code = f"camp_{channel}_{tag}"
        codes[channel] = code
        if not db_session.scalar(select(MessageTemplate.id).where(MessageTemplate.code == code)):
            _template(db_session, code, channel, approved)
        db_session.add(
            CadenceStep(
                cadence_id=cadence.id,
                step_no=number,
                day_offset=day,
                channel=channel,
                template_code=code,
                window_start=time(0, 0),
                window_end=time(23, 59),
            )
        )
    source = f"camp-test-{tag}"
    row = Campaign(
        name=f"Test campaign {tag}",
        cadence_id=cadence.id,
        segment_filter={"lead_source": [source]},
        status="draft",
        **campaign,
    )
    db_session.add(row)
    db_session.flush()
    return row, source, codes


def _lead(db_session, source, *, consent=True, **values) -> Lead:
    lead = Lead(
        crm_lead_id=f"CAMP-{uuid.uuid4()}",
        full_name="Asha Rao",
        first_name="Asha",
        phone_e164="+9170" + str(uuid.uuid4().int)[:8],
        lead_source=source,
        status=values.pop("status", "ready"),
        **values,
    )
    db_session.add(lead)
    db_session.flush()
    if consent:
        db_session.add(
            ConsentRecord(lead_id=lead.id, channel="whatsapp", status="granted", source="test")
        )
        db_session.flush()
    return lead


def _enrollment(db_session, campaign, lead):
    return db_session.scalar(
        select(CampaignEnrollment).where(
            CampaignEnrollment.campaign_id == campaign.id, CampaignEnrollment.lead_id == lead.id
        )
    )


def _launch(db_session, campaign):
    campaign_service.launch(db_session, campaign, None)
    campaign.starts_at = NOON - timedelta(hours=1)
    db_session.flush()


def test_launch_lists_what_blocks_it(db_session):
    campaign, _source, _codes = _world(db_session, approved=False)
    problems = campaign_service.launch_problems(db_session, campaign)
    assert any("no approved whatsapp template" in p for p in problems)
    with pytest.raises(BadRequestError, match="can't be launched"):
        campaign_service.launch(db_session, campaign, None)
    bad, _s, _c = _world(db_session)
    bad.segment_filter = {"colour": "blue"}
    assert any(
        "unknown segment keys" in p for p in campaign_service.launch_problems(db_session, bad)
    )


def test_tick_enrols_matching_leads_and_queues_the_first_whatsapp_template(db_session):
    campaign, source, _codes = _world(db_session)
    lead = _lead(db_session, source)
    other = _lead(db_session, "someone-else")  # does not match the segment
    _launch(db_session, campaign)
    result = campaign_service.tick(db_session, settings=SETTINGS, now=NOON)
    assert result.enrolled >= 1 and result.sent >= 1
    enrollment = _enrollment(db_session, campaign, lead)
    assert enrollment.status == "active" and enrollment.current_step == 1
    assert enrollment.next_step_at > NOON  # day 1, the email step
    assert _enrollment(db_session, campaign, other) is None
    db_session.refresh(lead)
    assert lead.status == "in_outreach" and lead.campaign_id == campaign.id
    template = db_session.scalars(
        select(Message).where(Message.lead_id == lead.id, Message.content_type == "template")
    ).one()
    assert template.content.startswith("Hi Asha")
    touchpoint = db_session.get(Touchpoint, template.touchpoint_id)
    assert touchpoint.status == "queued" and touchpoint.provider == "whatsapp_cloud"


def test_a_lead_is_never_enrolled_twice_or_while_active_elsewhere(db_session):
    campaign, source, _codes = _world(db_session)
    second, _s, _c = _world(db_session)
    second.segment_filter = {"lead_source": [source]}
    lead = _lead(db_session, source)
    _launch(db_session, campaign)
    _launch(db_session, second)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON + timedelta(minutes=1))
    rows = db_session.scalars(
        select(CampaignEnrollment).where(CampaignEnrollment.lead_id == lead.id)
    ).all()
    assert len(rows) == 1


def test_control_group_is_set_aside_and_never_contacted(db_session):
    campaign, source, _codes = _world(db_session, is_pilot=True, control_group_pct=50)
    campaign.control_group_pct = 100  # everyone, for the test
    lead = _lead(db_session, source)
    _launch(db_session, campaign)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON)
    enrollment = _enrollment(db_session, campaign, lead)
    assert enrollment.status == "stopped" and enrollment.stop_reason == "control_group"
    db_session.refresh(lead)
    assert lead.is_control_group is True and lead.status == "ready"
    assert db_session.scalar(select(Touchpoint.id).where(Touchpoint.lead_id == lead.id)) is None


def test_daily_lead_limit(db_session):
    campaign, source, _codes = _world(db_session, daily_lead_limit=1)
    _lead(db_session, source)
    _lead(db_session, source)
    _launch(db_session, campaign)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON)
    count = len(
        db_session.scalars(
            select(CampaignEnrollment).where(CampaignEnrollment.campaign_id == campaign.id)
        ).all()
    )
    assert count == 1


def test_a_reply_stops_the_campaign_for_that_lead(db_session):
    campaign, source, _codes = _world(db_session)
    lead = _lead(db_session, source)
    _launch(db_session, campaign)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON)
    lead.last_inbound_at = NOON + timedelta(hours=2)
    db_session.flush()
    later = NOON + timedelta(days=1, hours=1)
    campaign_service.tick(db_session, settings=SETTINGS, now=later)
    enrollment = _enrollment(db_session, campaign, lead)
    assert enrollment.status == "stopped" and enrollment.stop_reason == "replied"


def test_assigned_or_opted_out_leads_stop(db_session):
    campaign, source, _codes = _world(db_session)
    lead = _lead(db_session, source)
    _launch(db_session, campaign)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON)
    lead.do_not_contact = True
    db_session.flush()
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON + timedelta(days=1, hours=1))
    assert _enrollment(db_session, campaign, lead).stop_reason == "opted_out"


def test_a_step_that_cannot_run_is_skipped_and_no_reply_ends_unresponsive(db_session):
    campaign, source, _codes = _world(db_session)
    lead = _lead(db_session, source, consent=False)  # no WhatsApp consent; email is off
    _launch(db_session, campaign)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON)  # step 1 skipped
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON + timedelta(days=1, hours=1))
    enrollment = _enrollment(db_session, campaign, lead)
    assert enrollment.current_step == 2 and enrollment.status == "active"
    skipped = db_session.scalars(
        select(AuditLog).where(
            AuditLog.entity == "campaign_enrollment",
            AuditLog.entity_id == str(enrollment.id),
            AuditLog.action == "step_skipped",
        )
    ).all()
    assert len(skipped) == 2
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON + timedelta(days=4))
    db_session.refresh(enrollment)
    db_session.refresh(lead)
    assert enrollment.status == "completed" and lead.status == "unresponsive"


def test_paused_campaigns_do_nothing_until_resumed(db_session):
    campaign, source, _codes = _world(db_session)
    lead = _lead(db_session, source)
    _launch(db_session, campaign)
    campaign_service.pause(db_session, campaign, None)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON)
    assert _enrollment(db_session, campaign, lead) is None
    campaign_service.resume(db_session, campaign, None)
    campaign_service.tick(db_session, settings=SETTINGS, now=NOON)
    assert _enrollment(db_session, campaign, lead) is not None


def test_a_follow_up_template_goes_into_the_open_whatsapp_chat(db_session):
    _campaign, source, codes = _world(db_session)
    lead = _lead(db_session, source)
    first = conversation_service.send_whatsapp_template(
        db_session, lead.id, codes["whatsapp"], settings=SETTINGS
    )
    second = conversation_service.send_whatsapp_template(
        db_session, lead.id, codes["whatsapp"], settings=SETTINGS
    )
    assert first.conversation_id == second.conversation_id and first.id != second.id
    assert second.content_type == "template"


def test_campaign_api(api_client, auth_headers, db_session):
    campaign, source, _codes = _world(db_session)
    _lead(db_session, source)
    admin = auth_headers("admin")
    detail = api_client.get(f"/api/v1/campaigns/{campaign.id}/detail", headers=admin)
    assert detail.status_code == 200, detail.text
    assert detail.json()["launch_problems"] == [] and detail.json()["stats"]["enrolled"] == 0
    manager = auth_headers("manager")
    refused = api_client.post(f"/api/v1/campaigns/{campaign.id}/launch", headers=manager)
    assert refused.status_code == 403
    launched = api_client.post(f"/api/v1/campaigns/{campaign.id}/launch", headers=admin)
    assert launched.status_code == 200 and launched.json()["campaign"]["status"] == "running"
    paused = api_client.post(f"/api/v1/campaigns/{campaign.id}/pause", headers=admin)
    assert paused.json()["campaign"]["status"] == "paused"
    again = api_client.post(f"/api/v1/campaigns/{campaign.id}/launch", headers=admin)
    assert again.status_code == 400
    assert api_client.get(f"/api/v1/campaigns/{campaign.id}/detail",
                          headers=auth_headers("counsellor")).status_code == 403  # fmt: skip
