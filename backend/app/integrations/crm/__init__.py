"""CRM connectors. The core asks for "the CRM" and gets one of these; it never needs to know
which CRM it is (Dataverse now; LeadSquared, Zoho, Salesforce ... later, one file each).

    from app.integrations.crm import build_connector
    connector = build_connector(settings)   # None when CRM_PROVIDER=none
"""

from __future__ import annotations

from app.integrations.crm.base import (
    CheckResult,
    CrmActivityRecord,
    CrmConnector,
    CrmLeadRecord,
    CrmUpdate,
    TableStatus,
)
from app.integrations.crm.errors import CrmError, WriteBackDisabledError

__all__ = [
    "CheckResult",
    "CrmActivityRecord",
    "CrmConnector",
    "CrmError",
    "CrmLeadRecord",
    "CrmUpdate",
    "TableStatus",
    "WriteBackDisabledError",
    "build_connector",
]


def build_connector(settings, **options) -> CrmConnector | None:
    """The connector chosen by CRM_PROVIDER. Raises CrmError("config") when settings are
    missing or not allowed (e.g. CRM_WRITE_BACK_ENABLED=true while write-back does not exist)."""
    problems = settings.crm_config_problems()
    if problems:
        raise CrmError("config", "; ".join(problems))
    if settings.crm_provider == "none":
        return None
    if settings.crm_provider == "fake":
        from app.integrations.crm.fake import FakeConnector

        return FakeConnector()
    from app.integrations.crm.dataverse import build_dataverse_connector

    return build_dataverse_connector(settings, **options)
