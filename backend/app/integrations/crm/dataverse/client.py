"""Calls to the Dataverse Web API (OData v4, /api/data/v9.2).

- Reads (GET) are retried on 429 (waiting for Retry-After), 5xx and network errors.
- Writes are only allowed for the sandbox scripts (setup, seed), never for the connector:
  each write must pass allow_write=True, and the connector never does. Writes are retried
  only on 429, because then Dataverse did not run them.
- 401 gets one new token and one more try.
- Errors become CrmError with a clear message; tokens and secrets never appear in them.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

from app.integrations.crm.dataverse.auth import TokenProvider
from app.integrations.crm.errors import CrmError

logger = logging.getLogger("app.crm.dataverse")
API_PATH = "/api/data/v9.2/"
MAX_RETRY_AFTER = 120.0  # never wait longer than this for one retry
RETRY_STATUSES = {500, 502, 503, 504}


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]  # lower-case names
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


class Transport(Protocol):
    def send(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        params: dict | None,
        body: bytes | None,
        timeout: float,
    ) -> HttpResponse: ...


class HttpxTransport:
    """The real network transport."""

    def __init__(self) -> None:
        try:
            import httpx
        except ImportError as error:
            raise CrmError(
                "config", "The httpx package is not installed: run scripts\\setup.ps1"
            ) from error

        self._httpx = httpx
        self._client = httpx.Client(follow_redirects=False)

    def send(self, method, url, *, headers, params, body, timeout) -> HttpResponse:
        try:
            response = self._client.request(
                method, url, headers=headers, params=params, content=body, timeout=timeout
            )
        except self._httpx.TimeoutException:
            raise ConnectionError("timeout") from None
        except self._httpx.TransportError as error:
            raise ConnectionError(type(error).__name__) from None
        return HttpResponse(
            response.status_code,
            {k.lower(): v for k, v in response.headers.items()},
            response.content,
        )


def odata_string(value: str) -> str:
    """A text value inside an OData filter: 'O''Brien'."""
    return "'" + value.replace("'", "''") + "'"


def _crm_error(response: HttpResponse) -> tuple[str | None, str]:
    try:
        error = (response.json() or {}).get("error") or {}
    except (ValueError, AttributeError):
        return None, ""
    return error.get("code"), str(error.get("message") or "").strip()


def _retry_after(response: HttpResponse) -> float | None:
    try:
        return float(response.headers.get("retry-after", ""))
    except ValueError:
        return None


class DataverseClient:
    def __init__(
        self,
        base_url: str,
        tokens: TokenProvider,
        *,
        transport: Transport | None = None,
        timeout: float = 30,
        max_retries: int = 3,
        page_size: int = 500,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_url = self.base_url + API_PATH
        self._tokens = tokens
        self._transport = transport  # the network transport is opened on the first request
        self._timeout = timeout
        self._max_retries = max_retries
        self.page_size = page_size
        self._sleep = sleep

    # ---------------------------------------------------------------------------------
    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        allow_write: bool = False,
    ) -> HttpResponse:
        method = method.upper()
        if method != "GET" and not allow_write:
            raise CrmError("write_back_disabled", f"{method} is not allowed here: read-only client")
        url = path if path.startswith("https://") else self.api_url + path.lstrip("/")
        if not url.startswith(self.base_url + "/"):
            raise CrmError("unsafe", "Refusing to call an address outside DATAVERSE_URL")
        body = json.dumps(json_body).encode() if json_body is not None else None
        attempt, refreshed = 0, False
        while True:
            all_headers = {
                "Accept": "application/json",
                "OData-MaxVersion": "4.0",
                "OData-Version": "4.0",
                "Authorization": f"Bearer {self._tokens.get_token(force_refresh=refreshed)}",
                **({"Content-Type": "application/json; charset=utf-8"} if body else {}),
                **(headers or {}),
            }
            if self._transport is None:
                self._transport = HttpxTransport()
            try:
                response = self._transport.send(
                    method,
                    url,
                    headers=all_headers,
                    params=params,
                    body=body,
                    timeout=self._timeout,
                )
            except ConnectionError as error:
                if method == "GET" and attempt < self._max_retries:
                    attempt += 1
                    self._wait(2 ** (attempt - 1))
                    continue
                raise CrmError(
                    "unavailable", f"Dataverse is not reachable ({error}): {self.base_url}"
                ) from None
            if response.status == 401 and not refreshed:
                refreshed = True  # the token may have been revoked: one fresh login
                continue
            if response.status == 429 and attempt < self._max_retries:
                attempt += 1
                self._wait(_retry_after(response) or 2**attempt)
                continue
            if (
                response.status in RETRY_STATUSES
                and method == "GET"
                and attempt < self._max_retries
            ):
                attempt += 1
                self._wait(2 ** (attempt - 1))
                continue
            if response.status >= 400:
                raise self._error(method, path, response)
            return response

    def _wait(self, seconds: float) -> None:
        seconds = min(MAX_RETRY_AFTER, max(0.0, seconds))
        logger.info("Dataverse busy or unreachable: retrying in %.0f s", seconds)
        self._sleep(seconds)

    def _error(self, method: str, path: str, response: HttpResponse) -> CrmError:
        code, message = _crm_error(response)
        where = path.split("?")[0] if not path.startswith("https://") else "next page"
        text = f"{method} {where}: {message or 'HTTP ' + str(response.status)}"
        status = response.status
        if status == 401:
            kind, text = (
                "auth",
                (
                    "Dataverse refused the login. Is the app added as an Application user in this "
                    f"environment? ({text})"
                ),
            )
        elif status == 403:
            kind, text = (
                "permission",
                (
                    "The application user's security role does not allow this. Give it the role "
                    f"described in docs/dataverse_setup.md. ({text})"
                ),
            )
        elif status == 404:
            kind = "not_found"
        elif status == 412:
            kind = "conflict"
        elif status == 429:
            kind = "rate_limited"
        elif status >= 500:
            kind = "unavailable"
        else:
            kind = "bad_request"
        return CrmError(
            kind, text, status=status, retry_after=_retry_after(response), crm_code=code
        )

    # ---------------------------------------------------------------------------------
    def get(self, path: str, params: dict | None = None, *, formatted: bool = False) -> Any:
        headers = {}
        if formatted:
            headers["Prefer"] = (
                'odata.include-annotations="OData.Community.Display.V1.FormattedValue"'
            )
        return self.request("GET", path, params=params, headers=headers).json()

    def iter_rows(
        self, entity_set: str, params: dict, *, limit: int | None = None, formatted: bool = True
    ) -> Iterator[dict]:
        """All rows of a query, page by page (following @odata.nextLink)."""
        prefer = [f"odata.maxpagesize={self.page_size}"]
        if formatted:
            prefer.append('odata.include-annotations="OData.Community.Display.V1.FormattedValue"')
        headers = {"Prefer": ",".join(prefer)}
        response = self.request("GET", quote(entity_set), params=params, headers=headers)
        count = 0
        while True:
            data = response.json() or {}
            for row in data.get("value", []):
                yield row
                count += 1
                if limit and count >= limit:
                    return
            next_link = data.get("@odata.nextLink")
            if not next_link:
                return
            response = self.request("GET", next_link, headers=headers)
