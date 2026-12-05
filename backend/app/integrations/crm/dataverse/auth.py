"""Login to Dataverse with Microsoft Entra ID (OAuth 2.0 client credentials, via msal).

The app registration logs in as itself (an "application user" in the environment); no
person's password is involved. The token is kept in memory and reused until 5 minutes
before it expires. Neither the secret nor the token is ever logged or put in an error.
"""

from __future__ import annotations

import time
from typing import Protocol

from app.integrations.crm.errors import CrmError

REFRESH_MARGIN_SECONDS = 300


class TokenProvider(Protocol):
    def get_token(self, *, force_refresh: bool = False) -> str: ...


def _first_line(text: str | None) -> str:
    return (text or "").strip().splitlines()[0] if (text or "").strip() else ""


# AADSTS codes people hit most often, with what to do
_HINTS = {
    "AADSTS7000215": "the client secret is wrong (use the secret VALUE, not its ID)",
    "AADSTS7000222": "the client secret has expired: create a new one",
    "AADSTS700016": "DATAVERSE_CLIENT_ID is not an app in this tenant",
    "AADSTS90002": "DATAVERSE_TENANT_ID does not exist",
    "AADSTS900023": "DATAVERSE_TENANT_ID is not a valid tenant id",
    "AADSTS500011": "the environment URL is wrong, or Dataverse is not set up in it",
}


def explain_login_error(result: dict) -> str:
    description = _first_line(result.get("error_description"))
    for code, hint in _HINTS.items():
        if code in description:
            return f"{hint} ({code})"
    return description or str(result.get("error") or "unknown login error")


class MsalTokenProvider:
    def __init__(self, *, tenant_id: str, client_id: str, client_secret: str, resource: str):
        self._tenant_id = tenant_id
        self._client_id = client_id
        self._secret = client_secret
        self._scope = f"{resource.rstrip('/')}/.default"
        self._app = None
        self._token: str | None = None
        self._expires_at = 0.0

    def _application(self, fresh: bool):
        if self._app is None or fresh:
            try:
                import msal
            except ImportError as error:
                raise CrmError(
                    "config", "The msal package is not installed: run scripts\\setup.ps1"
                ) from error
            self._app = msal.ConfidentialClientApplication(
                self._client_id,
                authority=f"https://login.microsoftonline.com/{self._tenant_id}",
                client_credential=self._secret,
            )
        return self._app

    def get_token(self, *, force_refresh: bool = False) -> str:
        if not force_refresh and self._token and time.time() < self._expires_at:
            return self._token
        try:
            result = self._application(fresh=force_refresh).acquire_token_for_client(
                scopes=[self._scope]
            )
        except CrmError:
            raise
        except Exception as error:  # noqa: BLE001 - network problems inside msal
            raise CrmError(
                "unavailable", f"Cannot reach Microsoft login: {type(error).__name__}"
            ) from None
        if not result or "access_token" not in result:
            raise CrmError("auth", f"Microsoft login failed: {explain_login_error(result or {})}")
        self._token = result["access_token"]
        lifetime = float(result.get("expires_in") or 3600)
        self._expires_at = time.time() + max(60.0, lifetime - REFRESH_MARGIN_SECONDS)
        return self._token
