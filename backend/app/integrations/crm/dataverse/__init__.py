"""Microsoft Dataverse as a CRM (used as the test CRM). See docs/dataverse_setup.md."""

from __future__ import annotations

from app.integrations.crm.dataverse.auth import MsalTokenProvider
from app.integrations.crm.dataverse.client import DataverseClient
from app.integrations.crm.dataverse.connector import DataverseConnector


def build_client(settings, *, transport=None, tokens=None, sleep=None) -> DataverseClient:
    tokens = tokens or MsalTokenProvider(
        tenant_id=settings.dataverse_tenant_id,
        client_id=settings.dataverse_client_id,
        client_secret=settings.dataverse_client_secret.get_secret_value(),
        resource=settings.dataverse_url,
    )
    extra = {"sleep": sleep} if sleep else {}
    return DataverseClient(
        settings.dataverse_url,
        tokens,
        transport=transport,
        timeout=settings.crm_timeout_seconds,
        max_retries=settings.crm_max_retries,
        page_size=settings.crm_page_size,
        **extra,
    )


def build_dataverse_connector(settings, **client_options) -> DataverseConnector:
    return DataverseConnector(
        build_client(settings, **client_options),
        prefix=settings.dataverse_prefix,
        solution=settings.dataverse_solution,
    )
