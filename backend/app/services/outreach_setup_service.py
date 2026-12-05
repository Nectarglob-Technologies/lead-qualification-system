"""Templates, cadences and campaigns, setup only (Step 10). Nothing is sent in this step.

Message templates
* one per code + channel + language; variables are read from the text ({{first_name}}), and only
  known variables are allowed, so a typo like {{frist_name}} is caught when saving;
* email needs a subject; only email has one; body length limits per channel;
* approval: draft -> submitted -> approved / rejected. Approving records the provider's approval
  (WhatsApp template name, SMS DLT template id). Changing the text of a submitted or approved
  template puts it back to draft, because the provider approved the old text.

Cadences
* steps are replaced as a whole list (numbered 1..n in order); days never go backwards; sending
  windows stay inside 09:00-21:00; each step's template must exist for that channel;
* exactly one default cadence; the default cannot be deactivated;
* steps cannot change once any message was sent with them (create a new cadence instead).

Campaigns
* created and edited as drafts only; launching, pausing and enrolling leads is Step 22.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models import (
    Cadence,
    CadenceStep,
    Campaign,
    CampaignEnrollment,
    Lead,
    MessageTemplate,
    StaffUser,
    Touchpoint,
)
from app.models.enums import ApprovalStatus, CampaignStatus, OutboundChannel
from app.services.changes import apply_changes, audit, changed_fields, snapshot

KNOWN_VARIABLES = {
    "first_name",
    "full_name",
    "course",
    "programme",
    "university",
    "intake",
    "intake_date",
    "deadline",
    "offer",
    "offer_deadline",
    "fee",
    "emi",
    "link",
    "wa_link",
    "chat_link",
    "counsellor_name",
    "counsellor_phone",
}
BODY_LIMITS = {"whatsapp": 1024, "sms": 1000, "voice": 2000, "email": 20000}
EARLIEST, LATEST = time(9, 0), time(21, 0)  # contact hours
STEP_REQUIRES = {"phone_valid", "whatsapp_available", "email_valid"}
TEMPLATE_CONTENT = ("subject", "body")
TEMPLATE_FIELDS = (
    "subject",
    "body",
    "variables",
    "provider_template_name",
    "dlt_template_id",
    "approval_status",
    "is_active",
)
STEP_FIELDS = (
    "day_offset",
    "channel",
    "template_code",
    "window_start",
    "window_end",
    "max_attempts",
    "retry_gap_minutes",
    "condition",
)
CAMPAIGN_FIELDS = (
    "name",
    "description",
    "cadence_id",
    "segment_filter",
    "is_pilot",
    "control_group_pct",
    "daily_lead_limit",
    "starts_at",
    "ends_at",
)

_CODE = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
_VARIABLE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_VARIABLE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_SKIP_IF = re.compile(r"^[a-z][a-z0-9_]{1,59}$")


def _bad(message: str, details: Any = None) -> BadRequestError:
    return BadRequestError(message[:1].upper() + message[1:] + ".", details=details)


# ---------------------------------------------------------------------------
# Field rules
# ---------------------------------------------------------------------------
def normalise_template_code(value: str) -> str:
    code = str(value).strip().lower()
    if not _CODE.match(code):
        raise ValueError("code must be 2-60 lowercase letters, digits or _ (e.g. reconnect_d0)")
    return code


def allowed_variables(channel: str) -> set[str]:
    """What a template on this channel may use. WhatsApp and email: exactly what LQA fills in
    when it sends (campaign_rules.FILLABLE, also used by the launch check and the Templates
    page). SMS / voice (not built yet): the general list."""
    from app.services.campaign_rules import FILLABLE

    return set(FILLABLE[channel]) if channel in FILLABLE else KNOWN_VARIABLES


def template_variables(*texts: str | None, allowed: set[str] | None = None) -> list[str]:
    """Variables used in the texts, in order of first use. Raises ValueError for bad ones."""
    allowed = KNOWN_VARIABLES if allowed is None else allowed
    found: list[str] = []
    for text in texts:
        if not text:
            continue
        for raw in _VARIABLE.findall(text):
            if not _VARIABLE_NAME.match(raw):
                raise ValueError(f"'{{{{{raw}}}}}' is not a valid variable name")
            if raw not in allowed:
                raise ValueError(
                    f"unknown variable {{{{{raw}}}}}; you can use: "
                    + ", ".join("{{" + name + "}}" for name in sorted(allowed))
                )
            if raw not in found:
                found.append(raw)
        if text.count("{{") != text.count("}}"):
            raise ValueError("a {{variable}} is not closed")
    return found


def template_problems(channel: str, subject: str | None, body: str) -> list[str]:
    problems = []
    if channel == OutboundChannel.EMAIL and not subject:
        problems.append("an email template needs a subject")
    if channel != OutboundChannel.EMAIL and subject:
        problems.append(f"only email templates have a subject, not {channel}")
    limit = BODY_LIMITS[channel]
    if len(body) > limit:
        problems.append(f"a {channel} message can be at most {limit} characters ({len(body)} now)")
    return problems


def step_condition_problems(condition: Any) -> list[str]:
    if not isinstance(condition, dict):
        return ["condition must be a JSON object"]
    problems = []
    extra = set(condition) - {"requires", "skip_if"}
    if extra:
        problems.append(f"condition has unknown keys: {', '.join(sorted(extra))}")
    requires = condition.get("requires")
    if requires is not None and requires not in STEP_REQUIRES:
        problems.append(f"condition.requires must be one of: {', '.join(sorted(STEP_REQUIRES))}")
    skip_if = condition.get("skip_if")
    if skip_if is not None and (not isinstance(skip_if, str) or not _SKIP_IF.match(skip_if)):
        problems.append("condition.skip_if must be a lowercase name like crm_unreachable_3x")
    return problems


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
def template_query(*, code=None, channel=None, language=None, approval_status=None, active=None):
    stmt = select(MessageTemplate).order_by(
        MessageTemplate.code, MessageTemplate.channel, MessageTemplate.language
    )
    if code:
        stmt = stmt.where(MessageTemplate.code == code.strip().lower())
    if channel:
        stmt = stmt.where(MessageTemplate.channel == channel)
    if language:
        stmt = stmt.where(MessageTemplate.language == language.strip().lower())
    if approval_status:
        stmt = stmt.where(MessageTemplate.approval_status == approval_status)
    if active is not None:
        stmt = stmt.where(MessageTemplate.is_active.is_(active))
    return stmt


def get_template(session: Session, template_id: int) -> MessageTemplate:
    template = session.get(MessageTemplate, template_id)
    if template is None:
        raise NotFoundError("Template not found.")
    return template


def _check_template(channel: str, subject: str | None, body: str) -> list[str]:
    problems = template_problems(channel, subject, body)
    if problems:
        raise _bad(problems[0], details=problems)
    try:
        return template_variables(subject, body, allowed=allowed_variables(channel))
    except ValueError as error:
        raise _bad(str(error)) from error


def create_template(session: Session, data: Mapping[str, Any], actor) -> MessageTemplate:
    values = dict(data)
    code, channel, language = values["code"], values["channel"], values["language"]
    exists = session.scalar(
        select(MessageTemplate.id).where(
            MessageTemplate.code == code,
            MessageTemplate.channel == channel,
            MessageTemplate.language == language,
        )
    )
    if exists is not None:
        raise ConflictError(f"Template {code} already exists for {channel} / {language}.")
    values["variables"] = _check_template(channel, values.get("subject"), values["body"])
    values["approval_status"] = ApprovalStatus.DRAFT
    template = MessageTemplate(**values)
    session.add(template)
    session.flush()
    audit(session, "message_template", template.id, "create", actor, after=values)
    return template


def update_template(session: Session, template: MessageTemplate, changes: Mapping[str, Any], actor):
    changed = changed_fields(template, changes)
    if not changed:
        return template
    subject = changed.get("subject", template.subject)
    body = changed.get("body", template.body)
    if any(field in changed for field in TEMPLATE_CONTENT):
        changed["variables"] = _check_template(template.channel, subject, body)
        if template.approval_status != ApprovalStatus.DRAFT:
            changed["approval_status"] = ApprovalStatus.DRAFT  # the provider approved old text
    changed = changed_fields(template, changed)
    before = apply_changes(template, changed)
    session.flush()
    audit(session, "message_template", template.id, "update", actor, before=before, after=changed)
    return template


_TRANSITIONS = {
    "submit": ({ApprovalStatus.DRAFT, ApprovalStatus.REJECTED}, ApprovalStatus.SUBMITTED),
    "approve": ({ApprovalStatus.SUBMITTED}, ApprovalStatus.APPROVED),
    "reject": ({ApprovalStatus.SUBMITTED}, ApprovalStatus.REJECTED),
}


def change_approval(
    session: Session,
    template: MessageTemplate,
    action: str,
    actor,
    *,
    provider_template_name: str | None = None,
    dlt_template_id: str | None = None,
    note: str | None = None,
) -> MessageTemplate:
    allowed_from, target = _TRANSITIONS[action]
    if template.approval_status not in allowed_from:
        raise ConflictError(
            f"A {template.approval_status} template cannot be {target}: "
            f"allowed from {', '.join(sorted(allowed_from))}."
        )
    if action == "approve":
        if provider_template_name:
            template.provider_template_name = provider_template_name
        if dlt_template_id:
            template.dlt_template_id = dlt_template_id
        if template.channel == OutboundChannel.WHATSAPP and not template.provider_template_name:
            raise _bad("approving a WhatsApp template needs the provider_template_name")
        if template.channel == OutboundChannel.SMS and not template.dlt_template_id:
            raise _bad("approving an SMS template needs the DLT dlt_template_id")
    before = template.approval_status
    template.approval_status = target
    session.flush()
    audit(
        session,
        "message_template",
        template.id,
        action,
        actor,
        before={"approval_status": before},
        after={
            "approval_status": target,
            "provider_template_name": template.provider_template_name,
            "dlt_template_id": template.dlt_template_id,
            "note": note,
        },
    )
    return template


# ---------------------------------------------------------------------------
# Cadences
# ---------------------------------------------------------------------------
def cadence_query(*, active: bool | None = None):
    stmt = (
        select(Cadence)
        .options(selectinload(Cadence.steps))
        .order_by(Cadence.is_default.desc(), Cadence.name)
    )
    if active is not None:
        stmt = stmt.where(Cadence.is_active.is_(active))
    return stmt


def get_cadence(session: Session, cadence_id: int) -> Cadence:
    cadence = session.get(Cadence, cadence_id)
    if cadence is None:
        raise NotFoundError("Cadence not found.")
    return cadence


def template_coverage(session: Session, cadence: Cadence) -> dict[int, dict[str, str]]:
    """{step_no: {language: approval_status}} for each step's template."""
    codes = {step.template_code for step in cadence.steps}
    if not codes:
        return {}
    rows = session.execute(
        select(
            MessageTemplate.code,
            MessageTemplate.channel,
            MessageTemplate.language,
            MessageTemplate.approval_status,
        ).where(MessageTemplate.code.in_(codes), MessageTemplate.is_active.is_(True))
    ).all()
    coverage: dict[int, dict[str, str]] = {}
    for step in cadence.steps:
        coverage[step.step_no] = {
            language: status
            for code, channel, language, status in rows
            if code == step.template_code and channel == step.channel
        }
    return coverage


def _check_name(session: Session, model, name: str, own_id: int | None, label: str) -> None:
    stmt = select(model.id).where(func.lower(model.name) == name.lower())
    if own_id is not None:
        stmt = stmt.where(model.id != own_id)
    if session.scalar(stmt) is not None:
        raise ConflictError(f"A {label} named '{name}' already exists.")


def create_cadence(session: Session, data: Mapping[str, Any], actor) -> Cadence:
    _check_name(session, Cadence, data["name"], None, "cadence")
    cadence = Cadence(
        name=data["name"], description=data.get("description"), is_default=False, is_active=True
    )
    session.add(cadence)
    session.flush()
    audit(session, "cadence", cadence.id, "create", actor, after=dict(data))
    return cadence


def update_cadence(session: Session, cadence: Cadence, changes: Mapping[str, Any], actor):
    changed = changed_fields(cadence, changes)
    if not changed:
        return cadence
    if "name" in changed:
        _check_name(session, Cadence, changed["name"], cadence.id, "cadence")
    if changed.get("is_active") is False:
        if cadence.is_default:
            raise ConflictError(
                "The default cadence cannot be deactivated: make another default first."
            )
        _check_not_in_live_campaign(session, cadence)
    before = apply_changes(cadence, changed)
    session.flush()
    audit(session, "cadence", cadence.id, "update", actor, before=before, after=changed)
    return cadence


def make_default(session: Session, cadence: Cadence, actor) -> Cadence:
    if cadence.is_default:
        return cadence
    if not cadence.is_active:
        raise _bad("an inactive cadence cannot be the default")
    if not cadence.steps:
        raise _bad("a cadence without steps cannot be the default")
    previous = session.scalars(select(Cadence).where(Cadence.is_default.is_(True))).first()
    if previous is not None:
        previous.is_default = False
        session.flush()  # only one default allowed at a time
    cadence.is_default = True
    session.flush()
    audit(
        session,
        "cadence",
        cadence.id,
        "make_default",
        actor,
        after={"previous_default": previous.name if previous else None},
    )
    return cadence


def _check_not_in_live_campaign(session: Session, cadence: Cadence) -> None:
    live = session.scalars(
        select(Campaign.name).where(
            Campaign.cadence_id == cadence.id,
            Campaign.status.in_([CampaignStatus.RUNNING, CampaignStatus.PAUSED]),
        )
    ).all()
    if live:
        raise ConflictError(
            f"The cadence is used by running or paused campaigns: {', '.join(live)}."
        )


def replace_steps(session: Session, cadence: Cadence, steps: list[Mapping[str, Any]], actor):
    """Replace all steps; they are numbered 1..n in the order given."""
    if not steps:
        raise _bad("a cadence needs at least one step")
    _check_not_in_live_campaign(session, cadence)
    step_ids = [s.id for s in cadence.steps]
    if step_ids:
        sent = session.scalar(
            select(func.count())
            .select_from(Touchpoint)
            .where(Touchpoint.cadence_step_id.in_(step_ids))
        )
        if sent:
            raise ConflictError(
                "Messages were already sent with these steps, so they cannot change. "
                "Create a new cadence instead."
            )

    problems: list[str] = []
    previous_day = 0
    templates = {
        (code, channel)
        for code, channel in session.execute(
            select(MessageTemplate.code, MessageTemplate.channel).where(
                MessageTemplate.code.in_({s["template_code"] for s in steps}),
                MessageTemplate.is_active.is_(True),
            )
        )
    }
    for number, step in enumerate(steps, start=1):
        label = f"step {number}"
        if step["day_offset"] < previous_day:
            problems.append(f"{label}: day {step['day_offset']} is before the previous step's day")
        previous_day = step["day_offset"]
        if not EARLIEST <= step["window_start"] < step["window_end"] <= LATEST:
            problems.append(
                f"{label}: the sending window must be inside 09:00-21:00, start before end"
            )
        if step["max_attempts"] > 1 and step["retry_gap_minutes"] < 30:
            problems.append(f"{label}: with retries, retry_gap_minutes must be 30 or more")
        if (step["template_code"], step["channel"]) not in templates:
            problems.append(
                f"{label}: no active {step['channel']} template with code '{step['template_code']}'"
            )
        problems += [f"{label}: {p}" for p in step_condition_problems(step.get("condition") or {})]
    if problems:
        raise _bad(problems[0], details=problems)

    before = [{"step_no": s.step_no, **snapshot(s, STEP_FIELDS)} for s in cadence.steps]
    cadence.steps.clear()
    session.flush()  # remove old rows first: (cadence_id, step_no) is unique
    for number, step in enumerate(steps, start=1):
        values = {field: step.get(field) for field in STEP_FIELDS}
        values["condition"] = values["condition"] or {}
        cadence.steps.append(CadenceStep(step_no=number, **values))
    session.flush()
    after = [{"step_no": s.step_no, **snapshot(s, STEP_FIELDS)} for s in cadence.steps]
    audit(
        session,
        "cadence",
        cadence.id,
        "replace_steps",
        actor,
        before={"steps": before},
        after={"steps": after},
    )
    return cadence


# ---------------------------------------------------------------------------
# Campaigns (drafts only in this step)
# ---------------------------------------------------------------------------
def campaign_query(*, status: str | None = None, cadence_id: int | None = None):
    stmt = select(Campaign).order_by(Campaign.created_at.desc(), Campaign.id.desc())
    if status:
        stmt = stmt.where(Campaign.status == status)
    if cadence_id is not None:
        stmt = stmt.where(Campaign.cadence_id == cadence_id)
    return stmt


def get_campaign(session: Session, campaign_id: int) -> Campaign:
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise NotFoundError("Campaign not found.")
    return campaign


def _check_campaign(session: Session, values: Mapping[str, Any]) -> None:
    cadence = session.get(Cadence, values["cadence_id"])
    if cadence is None:
        raise _bad(f"cadence {values['cadence_id']} was not found")
    if not cadence.is_active:
        raise _bad(f"cadence '{cadence.name}' is not active")
    starts, ends = values.get("starts_at"), values.get("ends_at")
    if starts and ends and ends <= starts:
        raise _bad("ends_at must be after starts_at")
    if values.get("control_group_pct") and not values.get("is_pilot"):
        raise _bad("a control group is only used in a pilot campaign: set is_pilot or use 0%")


def create_campaign(session: Session, data: Mapping[str, Any], actor: StaffUser | None) -> Campaign:
    values = dict(data)
    if values.get("cadence_id") is None:
        default = session.scalars(select(Cadence).where(Cadence.is_default.is_(True))).first()
        if default is None:
            raise _bad("there is no default cadence: give a cadence_id")
        values["cadence_id"] = default.id
    _check_name(session, Campaign, values["name"], None, "campaign")
    _check_campaign(session, values)
    campaign = Campaign(
        status=CampaignStatus.DRAFT, created_by=actor.id if actor else None, **values
    )
    session.add(campaign)
    session.flush()
    audit(session, "campaign", campaign.id, "create", actor, after=values)
    return campaign


def _require_draft(campaign: Campaign) -> None:
    if campaign.status != CampaignStatus.DRAFT:
        raise ConflictError(
            f"The campaign is {campaign.status}; only draft campaigns can be edited."
        )


def update_campaign(session: Session, campaign: Campaign, changes: Mapping[str, Any], actor):
    _require_draft(campaign)
    changed = changed_fields(campaign, changes)
    if not changed:
        return campaign
    if "name" in changed:
        _check_name(session, Campaign, changed["name"], campaign.id, "campaign")
    _check_campaign(session, {**snapshot(campaign, CAMPAIGN_FIELDS), **changed})
    before = apply_changes(campaign, changed)
    session.flush()
    audit(session, "campaign", campaign.id, "update", actor, before=before, after=changed)
    return campaign


def delete_campaign(session: Session, campaign: Campaign, actor) -> None:
    _require_draft(campaign)
    used = session.scalar(
        select(func.count())
        .select_from(CampaignEnrollment)
        .where(CampaignEnrollment.campaign_id == campaign.id)
    ) or session.scalar(
        select(func.count()).select_from(Lead).where(Lead.campaign_id == campaign.id)
    )
    if used:
        raise ConflictError("Leads are linked to this campaign, so it cannot be deleted.")
    before = snapshot(campaign, CAMPAIGN_FIELDS)
    session.delete(campaign)
    session.flush()
    audit(session, "campaign", campaign.id, "delete", actor, before=before)
