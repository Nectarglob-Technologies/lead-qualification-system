"""Sign in to Microsoft Graph as the app itself (OAuth 2.0 client credentials, via msal).

No person's password is involved. Mailbox access comes ONLY from Exchange RBAC for
Applications, scoped to one mailbox (docs/email_outlook.md). The token is kept in memory
until 5 minutes before it expires. Neither the secret nor the token is ever logged.
"""

from __future__ import annotations

import time

from app.integrations.email.errors import EmailError

GRAPH_SCOPE = "https://graph.microsoft.com/.default"
REFRESH_MARGIN_SECONDS = 300

_HINTS = {
    "AADSTS7000215": "GRAPH_CLIENT_SECRET is wrong (use the secret VALUE, not its ID)",
    "AADSTS7000222": "GRAPH_CLIENT_SECRET has expired: create a new one",
    "AADSTS700016": "GRAPH_CLIENT_ID is not an app in this tenant",
    "AADSTS90002": "GRAPH_TENANT_ID does not exist",
    "AADSTS900023": "GRAPH_TENANT_ID is not a valid tenant id",
}


def explain_login_error(result: dict) -> str:
    text = (result.get("error_description") or "").strip()
    first = text.splitlines()[0] if text else ""
    for code, hint in _HINTS.items():
        if code in first:
            return f"{hint} ({code})"
    return first or str(result.get("error") or "unknown login error")


class GraphTokenProvider:
    def __init__(self, *, tenant_id: str, client_id: str, client_secret: str):
        self._tenant_id = tenant_id
        self._client_id = client_id
        self._secret = client_secret
        self._app = None
        self._token: str | None = None
        self._expires_at = 0.0

    def _application(self):
        if self._app is None:
            try:
                import msal
            except ImportError as error:
                raise EmailError(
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
            result = self._application().acquire_token_for_client(scopes=[GRAPH_SCOPE])
        except EmailError:
            raise
        except Exception as error:  # noqa: BLE001 - network problems inside msal
            raise EmailError(
                "unavailable", "Could not reach Microsoft sign-in", retryable=True
            ) from error
        if "access_token" not in result:
            raise EmailError("config", "Microsoft sign-in failed: " + explain_login_error(result))
        self._token = result["access_token"]
        self._expires_at = (
            time.time() + int(result.get("expires_in", 3600)) - REFRESH_MARGIN_SECONDS
        )
        return self._token


def _certificate_credential(path: str, password: str | None) -> dict:
    """Load the private key and thumbprint MSAL needs from a PFX file."""
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            NoEncryption,
            PrivateFormat,
            pkcs12,
        )

        with open(path, "rb") as handle:
            data = handle.read()
        key, cert, _ = pkcs12.load_key_and_certificates(
            data, password.encode() if password else None
        )
    except FileNotFoundError as error:
        raise EmailError("config", f"GRAPH_CERTIFICATE_PATH not found: {path}") from error
    except (ValueError, TypeError) as error:
        raise EmailError(
            "config", "The certificate could not be opened (check its password)"
        ) from error
    if key is None or cert is None:
        raise EmailError("config", "The .pfx file must contain a certificate and its key")
    return {
        "private_key": key.private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        ).decode(),
        "thumbprint": cert.fingerprint(hashes.SHA1()).hex(),  # noqa: S303 - required by MSAL
        "public_certificate": cert.public_bytes(Encoding.PEM).decode(),
    }


class ManagedIdentityTokenProvider:
    """Acquire Graph tokens from an Azure VM or Arc managed identity endpoint."""

    def __init__(self, client_id: str = ""):
        self.client_id = client_id.strip()
        self._app = None
        self._token: str | None = None
        self._expires_at = 0.0

    def get_token(self, *, force_refresh: bool = False) -> str:
        if not force_refresh and self._token and time.time() < self._expires_at:
            return self._token
        try:
            if self._app is None:
                import msal
                import requests

                identity = (
                    msal.UserAssignedManagedIdentity(client_id=self.client_id)
                    if self.client_id
                    else msal.SystemAssignedManagedIdentity()
                )
                self._app = msal.ManagedIdentityClient(identity, http_client=requests.Session())
            result = self._app.acquire_token_for_client(resource="https://graph.microsoft.com")
        except Exception as error:  # noqa: BLE001 - no identity endpoint or MSAL failure
            raise EmailError(
                "unavailable",
                "Could not acquire a Microsoft Graph managed identity token",
                retryable=True,
            ) from error
        if "access_token" not in result:
            raise EmailError(
                "config", "Managed identity sign-in failed: " + explain_login_error(result)
            )
        self._token = result["access_token"]
        self._expires_at = (
            time.time() + int(result.get("expires_in", 3600)) - REFRESH_MARGIN_SECONDS
        )
        return self._token


def token_provider(settings):
    """Build the configured Graph sign-in provider."""
    if settings.graph_auth_mode == "managed_identity":
        return ManagedIdentityTokenProvider(settings.graph_managed_identity_client_id)
    secret: str | dict
    if settings.graph_auth_mode == "certificate":
        secret = _certificate_credential(
            settings.graph_certificate_path,
            settings.graph_certificate_password.get_secret_value() or None,
        )
    else:
        secret = settings.graph_client_secret.get_secret_value()
    return GraphTokenProvider(
        tenant_id=settings.graph_tenant_id,
        client_id=settings.graph_client_id,
        client_secret=secret,
    )
