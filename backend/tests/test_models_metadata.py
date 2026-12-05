"""The models are complete and correctly configured (no database needed)."""

from __future__ import annotations

from enum import Enum, StrEnum

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("pgvector")

from sqlalchemy.orm import configure_mappers  # noqa: E402

import app.models  # noqa: E402,F401
from app.db.base import Base  # noqa: E402
from app.db.types import EnumSafeText  # noqa: E402
from app.models import enums  # noqa: E402

EXPECTED_TABLES = {
    "staff_user", "staff_credential", "programme", "programme_eligibility_rule", "offer", "intake",
    "data_point", "answer_option", "question", "programme_data_point", "scoring_config",
    "engagement_rule", "override_rule", "message_template", "cadence", "cadence_step",
    "campaign", "lead", "lead_source_record", "lead_contact_check", "consent_record",
    "suppression_list", "crm_history", "campaign_enrollment", "conversation", "touchpoint",
    "message", "call_record", "qualification_answer", "eligibility_result", "ai_analysis",
    "score_history", "assignment", "disposition", "callback", "integration_sync_log",
    "audit_log", "kb_document", "kb_chunk", "import_batch",
    "whatsapp_identity", "whatsapp_webhook_event",
    "email_event", "mailbox_sync",
}  # fmt: skip


def test_all_44_tables_are_modelled_in_schema_lq():
    tables = Base.metadata.tables
    assert {t.name for t in tables.values()} == EXPECTED_TABLES
    assert len(tables) == 44
    assert all(t.schema == "lq" for t in tables.values())


def test_every_table_has_a_primary_key():
    for table in Base.metadata.tables.values():
        assert table.primary_key.columns, f"{table.name} has no primary key"


def test_all_relationships_configure_without_errors():
    # Raises if any relationship is ambiguous or points at a missing class/column
    configure_mappers()


def test_enum_values_are_stored_not_names():
    processor = EnumSafeText().process_bind_param
    assert processor(enums.LeadStatus.QUALIFIED, None) == "qualified"
    assert processor("qualified", None) == "qualified"
    assert processor(None, None) is None


def test_enums_are_str_enums_with_lowercase_values():
    found = 0
    for obj in vars(enums).values():
        if isinstance(obj, type) and issubclass(obj, Enum) and obj not in (Enum, StrEnum):
            found += 1
            assert issubclass(obj, StrEnum), obj
            for member in obj:
                assert member.value == member.value.lower(), (obj, member)
    assert found >= 40


def test_generated_and_server_filled_columns_are_marked():
    tables = Base.metadata.tables
    assert tables["lq.kb_chunk"].c.tsv.computed is not None  # never written by the app
    assert tables["lq.lead"].c.created_at.server_default is not None
    assert tables["lq.lead"].c.updated_at.server_onupdate is not None
    assert tables["lq.lead"].c.id.server_default is not None  # gen_random_uuid()
    assert tables["lq.data_point"].c.id.identity is not None  # GENERATED ALWAYS AS IDENTITY
