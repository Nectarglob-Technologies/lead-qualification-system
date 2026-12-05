"""scripts/export_openapi.py: the API description the frontend's types are generated from."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("fastapi")

from tests.api.conftest import make_settings  # noqa: E402

# Schemas the frontend checks itself against (frontend/src/api/contract.ts)
FRONTEND_SCHEMAS = {
    "ErrorBody",
    "MeOut",
    "TokenOut",
    "HealthResponse",
    "AIStatusOut",
    "ProgrammeSummary",
    "ImportRowOut",
    "ImportReportOut",
    "ImportBatchSummary",
    "ImportBatchOut",
    "LeadSummary",
    "ContactCheckOut",
    "ConsentOut",
    "SourceRecordOut",
    "CrmHistoryOut",
    "AnswerOut",
    "LeadDetail",
    "ProcessOut",
    "PossibleDuplicateOut",
    "SuppressionOut",
    "LoginIn",
    "ChangePasswordIn",
    "ConsentIn",
    "SuppressionIn",
    "MergeIn",
    "NotDuplicateIn",
    "ProcessIn",
}


def test_export_writes_the_schemas_the_frontend_uses(tmp_path, monkeypatch):
    from scripts import export_openapi

    import app.main

    real = app.main.create_app
    monkeypatch.setattr(app.main, "create_app", lambda: real(make_settings()))
    out = tmp_path / "openapi.json"
    assert export_openapi.main([str(out)]) == 0
    spec = json.loads(out.read_text(encoding="utf-8"))
    assert "/api/v1/leads" in spec["paths"] and "/health" in spec["paths"]
    missing = FRONTEND_SCHEMAS - set(spec["components"]["schemas"])
    assert not missing, f"renamed or removed (update frontend/src/api/contract.ts): {missing}"


def test_export_works_with_docs_switched_off(tmp_path, monkeypatch):
    from scripts import export_openapi

    import app.main

    real = app.main.create_app
    monkeypatch.setattr(app.main, "create_app", lambda: real(make_settings(api_docs_enabled=False)))
    out = tmp_path / "openapi.json"
    assert export_openapi.main([str(out)]) == 0
    assert "/api/v1/leads" in json.loads(out.read_text(encoding="utf-8"))["paths"]
