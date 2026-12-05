"""Dataverse Web API client: retries, token refresh, errors, paging, read-only guard."""

import json

import pytest
from tests.crm.fake_dataverse import BASE, StaticTokens

from app.integrations.crm.dataverse.client import DataverseClient, HttpResponse
from app.integrations.crm.errors import CrmError

SECRET = "super-secret-value-123"


class Scripted:
    """Answers requests from a list: (status, body, headers) or an exception."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def send(self, method, url, *, headers, params, body, timeout):
        self.requests.append({"method": method, "url": url, "headers": headers, "params": params})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, data, extra = (answer + ({},))[:3] if len(answer) == 2 else answer
        return HttpResponse(status, extra, json.dumps(data).encode() if data is not None else b"")


def make(*answers, retries=3):
    sleeps, tokens = [], StaticTokens()
    transport = Scripted(*answers)
    client = DataverseClient(
        BASE, tokens, transport=transport, max_retries=retries, sleep=sleeps.append
    )
    return client, transport, sleeps, tokens


def error(code="0x8004", message="boom"):
    return {"error": {"code": code, "message": message}}


def test_get_sends_token_and_odata_headers():
    client, transport, _, _ = make((200, {"UserId": "u1"}))
    assert client.get("WhoAmI") == {"UserId": "u1"}
    sent = transport.requests[0]
    assert sent["url"] == f"{BASE}/api/data/v9.2/WhoAmI"
    assert sent["headers"]["Authorization"] == "Bearer token-1"
    assert sent["headers"]["OData-Version"] == "4.0"


def test_429_waits_for_retry_after():
    client, _, sleeps, _ = make((429, error(), {"retry-after": "7"}), (200, {"ok": 1}))
    assert client.get("x") == {"ok": 1}
    assert sleeps == [7.0]


def test_retry_after_is_capped():
    client, _, sleeps, _ = make((429, error(), {"retry-after": "9999"}), (200, {}))
    client.get("x")
    assert sleeps == [120.0]


def test_server_errors_are_retried_then_reported():
    client, transport, sleeps, _ = make(
        (503, error()), (502, error()), (504, error()), (500, error())
    )
    with pytest.raises(CrmError) as err:
        client.get("x")
    assert err.value.kind == "unavailable" and err.value.retryable
    assert sleeps == [1, 2, 4] and len(transport.requests) == 4


def test_network_errors_are_retried():
    client, _, sleeps, _ = make(ConnectionError("timeout"), (200, {"ok": 1}))
    assert client.get("x") == {"ok": 1}
    assert sleeps == [1]
    client, _, _, _ = make(*[ConnectionError("timeout")] * 4)
    with pytest.raises(CrmError) as err:
        client.get("x")
    assert err.value.kind == "unavailable" and "not reachable" in err.value.message


def test_401_gets_one_fresh_token():
    client, transport, _, tokens = make((401, error()), (200, {"ok": 1}))
    assert client.get("x") == {"ok": 1}
    assert tokens.calls == [False, True]
    assert transport.requests[1]["headers"]["Authorization"] == "Bearer token-2"


def test_401_twice_explains_the_application_user():
    client, _, _, _ = make((401, error()), (401, error()))
    with pytest.raises(CrmError) as err:
        client.get("x")
    assert err.value.kind == "auth" and "Application user" in err.value.message


@pytest.mark.parametrize(
    ("status", "kind", "words"),
    [
        (403, "permission", "security role"),
        (404, "not_found", "Record not there"),
        (400, "bad_request", "Record not there"),
        (412, "conflict", "Record not there"),
    ],
)
def test_errors_become_crm_errors(status, kind, words):
    client, _, sleeps, _ = make((status, error("0x80040217", "Record not there")))
    with pytest.raises(CrmError) as err:
        client.get("yp_enquiries")
    assert err.value.kind == kind and words in err.value.message
    assert err.value.crm_code == "0x80040217" and err.value.status == status
    assert sleeps == []  # not retried


def test_writes_need_explicit_permission():
    client, transport, _, _ = make()
    for method in ("POST", "PATCH", "PUT", "DELETE"):
        with pytest.raises(CrmError) as err:
            client.request(method, "yp_enquiries", json_body={"a": 1})
        assert err.value.kind == "write_back_disabled"
    assert transport.requests == []  # nothing was sent


def test_writes_are_not_retried_on_server_errors():
    client, transport, _, _ = make((503, error()))
    with pytest.raises(CrmError):
        client.request("POST", "yp_enquiries", json_body={}, allow_write=True)
    assert len(transport.requests) == 1


def test_refuses_addresses_outside_the_environment():
    client, transport, _, _ = make()
    with pytest.raises(CrmError) as err:
        client.request("GET", "https://evil.example.com/api/data/v9.2/x")
    assert err.value.kind == "unsafe" and transport.requests == []


def test_pages_are_followed_and_limit_stops_early():
    next_link = f"{BASE}/api/data/v9.2/yp_enquiries?$skiptoken=2"
    client, transport, _, _ = make(
        (200, {"value": [{"n": 1}, {"n": 2}], "@odata.nextLink": next_link}),
        (200, {"value": [{"n": 3}]}),
    )
    assert [r["n"] for r in client.iter_rows("yp_enquiries", {"$select": "n"})] == [1, 2, 3]
    assert transport.requests[1]["url"] == next_link
    assert "odata.maxpagesize=500" in transport.requests[0]["headers"]["Prefer"]
    client, transport, _, _ = make(
        (200, {"value": [{"n": 1}, {"n": 2}], "@odata.nextLink": next_link})
    )
    assert len(list(client.iter_rows("yp_enquiries", {}, limit=1))) == 1
    assert len(transport.requests) == 1


def test_errors_never_contain_the_secret_or_token():
    client, _, _, _ = make((400, error("x", "bad request")))
    with pytest.raises(CrmError) as err:
        client.get("x")
    assert SECRET not in str(err.value) and "token-" not in str(err.value)
