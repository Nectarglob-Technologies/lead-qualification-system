"""Python enums contain exactly the values the database CHECK constraints allow."""

from __future__ import annotations

import re

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import text  # noqa: E402

from app.db.session import get_engine  # noqa: E402
from app.models import enums as e  # noqa: E402

pytestmark = pytest.mark.integration

# (table, column) -> enum
COLUMN_ENUMS = {
    ("staff_user", "role"): e.StaffRole,
    ("programme", "level"): e.ProgrammeLevel,
    ("programme", "mode"): e.ProgrammeMode,
    ("programme_eligibility_rule", "min_qualification"): e.Qualification,
    ("data_point", "dimension"): e.Dimension,
    ("data_point", "value_type"): e.ValueType,
    ("question", "channel"): e.QuestionChannel,
    ("scoring_config", "status"): e.ConfigStatus,
    ("override_rule", "effect"): e.OverrideEffect,
    ("override_rule", "tier"): e.Tier,
    ("message_template", "channel"): e.OutboundChannel,
    ("message_template", "approval_status"): e.ApprovalStatus,
    ("cadence_step", "channel"): e.OutboundChannel,
    ("campaign", "status"): e.CampaignStatus,
    ("lead", "status"): e.LeadStatus,
    ("lead", "current_tier"): e.LeadTier,
    ("consent_record", "channel"): e.ConsentChannel,
    ("consent_record", "status"): e.ConsentStatus,
    ("import_batch", "kind"): e.ImportKind,
    ("import_batch", "status"): e.ImportStatus,
    ("campaign_enrollment", "status"): e.EnrollmentStatus,
    ("conversation", "channel"): e.ConversationChannel,
    ("conversation", "status"): e.ConversationStatus,
    ("touchpoint", "channel"): e.ConversationChannel,
    ("touchpoint", "direction"): e.Direction,
    ("touchpoint", "status"): e.TouchpointStatus,
    ("message", "direction"): e.Direction,
    ("message", "sender"): e.MessageSender,
    ("message", "content_type"): e.ContentType,
    ("call_record", "outcome"): e.CallOutcome,
    ("qualification_answer", "source"): e.AnswerSource,
    ("eligibility_result", "status"): e.EligibilityStatus,
    ("eligibility_result", "checked_by"): e.EligibilityCheckedBy,
    ("ai_analysis", "sentiment"): e.Sentiment,
    ("score_history", "trigger"): e.ScoreTrigger,
    ("score_history", "tier_calculated"): e.LeadTier,
    ("score_history", "tier_final"): e.LeadTier,
    ("assignment", "status"): e.AssignmentStatus,
    ("disposition", "disposition"): e.DispositionType,
    ("disposition", "score_feedback"): e.ScoreFeedback,
    ("callback", "status"): e.CallbackStatus,
    ("callback", "requested_via"): e.CallbackRequestedVia,
    ("integration_sync_log", "system"): e.SyncSystem,
    ("integration_sync_log", "direction"): e.SyncDirection,
    ("integration_sync_log", "status"): e.SyncStatus,
    ("audit_log", "actor_type"): e.ActorType,
    ("kb_document", "source_type"): e.KbSourceType,
    ("kb_document", "status"): e.KbStatus,
}

CHECKS_SQL = text(
    """
    SELECT rel.relname AS table_name, pg_get_constraintdef(con.oid) AS definition
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
    WHERE nsp.nspname = 'lq' AND con.contype = 'c'
    """
)


@pytest.fixture(scope="module")
def allowed_values():
    """(table, column) -> set of values from 'column = ANY (ARRAY[...])' checks."""
    result: dict[tuple[str, str], set[str]] = {}
    with get_engine().connect() as conn:
        for table_name, definition in conn.execute(CHECKS_SQL):
            match = re.search(r"\((\w+) = ANY \(ARRAY\[(.*)\]\)\)", definition)
            if match:
                column, values = match.group(1), match.group(2)
                result[(table_name, column)] = set(re.findall(r"'([^']*)'::text", values))
    return result


@pytest.mark.parametrize(("table", "column"), sorted(COLUMN_ENUMS))
def test_enum_matches_check_constraint(allowed_values, table, column):
    assert (table, column) in allowed_values, f"no CHECK constraint found for {table}.{column}"
    enum_values = {member.value for member in COLUMN_ENUMS[(table, column)]}
    assert enum_values == allowed_values[(table, column)], f"{table}.{column}"
