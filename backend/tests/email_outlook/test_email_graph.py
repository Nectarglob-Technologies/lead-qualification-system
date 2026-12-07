"""The Microsoft Graph mail client, through an intercepted transport (never the network)."""

import json

import httpx
import pytest

from app.core.config import Settings
from app.integrations.email.errors import EmailError
from app.integrations.email.graph import GRAPH, GraphMailClient


class Tokens:
    def get_token(self, *, force_refresh=False):
        return "fake-token-not-real"


def settings(**overrides):
    values = dict(
        app_env="development",
        email_enabled=True,
        email_live_send_enabled=True,
        email_test_recipients="me@gmail.com",
        graph_tenant_id="tenant",
        graph_client_id="client",
        graph_client_secret="secret",
        email_mailbox="you@yangpoo.com",
        email_link_secret="l" * 40,
    )
    values.update(overrides)
    return Settings(_env_file=None, **values)


def client_with(handler, **overrides):
    return GraphMailClient(settings(**overrides), Tokens(), transport=httpx.MockTransport(handler))


def test_draft_then_send_to_a_test_recipient():
    calls = []

    def handle(request):
        calls.append(request)
        if str(request.url).endswith("/send"):
            return httpx.Response(202)
        return httpx.Response(
            201,
            json={"id": "AAMk1", "internetMessageId": "<m1@x>", "conversationId": "conv1"},
        )

    with client_with(handle) as client:
        draft = client.create_draft("Me@Gmail.com", "[Yangpoo #K7Q2X9] Hi", "<p>Hi</p>")
        client.send_draft(draft.id, "me@gmail.com")
    assert (draft.id, draft.internet_message_id, draft.conversation_id) == (
        "AAMk1",
        "<m1@x>",
        "conv1",
    )
    assert str(calls[0].url) == f"{GRAPH}/users/you@yangpoo.com/messages"
    body = json.loads(calls[0].content)
    assert body["toRecipients"][0]["emailAddress"]["address"] == "Me@Gmail.com"
    assert body["body"]["contentType"] == "HTML"
    assert str(calls[1].url) == f"{GRAPH}/users/you@yangpoo.com/messages/AAMk1/send"
    assert calls[0].headers["Authorization"] == "Bearer fake-token-not-real"


@pytest.mark.parametrize(
    ("overrides", "to", "kind"),
    [
        ({"email_enabled": False}, "me@gmail.com", "disabled"),
        ({"email_live_send_enabled": False}, "me@gmail.com", "disabled"),
        ({}, "student@gmail.com", "not_allowed"),
        ({}, "not-an-address", "bad_request"),
    ],
)
def test_sending_is_refused_before_any_call(overrides, to, kind):
    calls = []
    with (
        client_with(lambda r: calls.append(r), **overrides) as client,
        pytest.raises(EmailError) as refused,
    ):
        client.create_draft(to, "s", "h")
    assert refused.value.kind in (kind, "draft_failed") and refused.value.not_sent
    assert calls == []


def test_production_with_recipients_all_sends_to_anyone():
    def handle(request):
        return httpx.Response(201, json={"id": "D1"})

    with client_with(
        handle, app_env="production", email_recipients="all", email_test_recipients=""
    ) as client:
        assert client.create_draft("student@gmail.com", "s", "h").id == "D1"


def test_production_sends_only_to_test_recipients_by_default():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(201, json={"id": "D1"})

    with client_with(handle, app_env="production") as client:  # EMAIL_RECIPIENTS=test
        with pytest.raises(EmailError, match="EMAIL_TEST_RECIPIENTS") as refused:
            client.create_draft("student@gmail.com", "s", "h")
        assert refused.value.kind == "not_allowed" and calls == []
        assert client.create_draft("me@gmail.com", "s", "h").id == "D1"


def test_draft_failures_are_never_unknown():
    def timeout(request):
        raise httpx.ReadTimeout("slow")

    with client_with(timeout) as client, pytest.raises(EmailError) as error:
        client.create_draft("me@gmail.com", "s", "h")
    assert error.value.kind == "draft_failed" and error.value.not_sent


def test_send_timeout_and_5xx_are_unknown_but_4xx_is_not_sent():
    def timeout(request):
        raise httpx.ReadTimeout("slow")

    with client_with(timeout) as client, pytest.raises(EmailError) as error:
        client.send_draft("D1", "me@gmail.com")
    assert error.value.kind == "timeout" and not error.value.not_sent
    with client_with(lambda r: httpx.Response(503)) as client, pytest.raises(EmailError) as error:
        client.send_draft("D1", "me@gmail.com")
    assert not error.value.not_sent
    with client_with(lambda r: httpx.Response(400)) as client, pytest.raises(EmailError) as error:
        client.send_draft("D1", "me@gmail.com")
    assert error.value.not_sent
    with client_with(lambda r: httpx.Response(403)) as client, pytest.raises(EmailError) as error:
        client.send_draft("D1", "me@gmail.com")
    assert "RBAC" in str(error.value) and "fake-token" not in str(error.value)


def test_only_the_named_folder_is_looked_up_top_level_then_under_inbox():
    calls = []

    def handle(request):
        calls.append(str(request.url))
        if "/inbox/childFolders" in str(request.url):
            return httpx.Response(200, json={"value": [{"id": "F-LQA", "displayName": "LQA"}]})
        return httpx.Response(200, json={"value": []})

    with client_with(handle) as client:
        assert client.find_folder("LQA") == "F-LQA"
    assert len(calls) == 2
    assert all("displayName" in url and "LQA" in url for url in calls)
    assert "/mailFolders/inbox/childFolders" in calls[1]
    with (
        client_with(lambda r: httpx.Response(200, json={"value": []})) as client,
        pytest.raises(EmailError, match="No folder called 'LQA'"),
    ):
        client.find_folder("LQA")


def test_delta_follows_pages_and_returns_the_new_delta_link():
    pages = {
        "first": {"value": [{"id": "m1"}], "@odata.nextLink": f"{GRAPH}/next-page"},
        "next": {"value": [{"id": "m2"}], "@odata.deltaLink": f"{GRAPH}/delta-token"},
    }
    urls = []

    def handle(request):
        urls.append(str(request.url))
        return httpx.Response(200, json=pages["next" if "next-page" in urls[-1] else "first"])

    with client_with(handle) as client:
        items, link = client.delta("F-LQA", None)
    assert [i["id"] for i in items] == ["m1", "m2"] and link == f"{GRAPH}/delta-token"
    assert "/mailFolders/F-LQA/messages/delta" in urls[0]
    assert "/inbox/messages" not in urls[0]


def test_an_expired_delta_link_starts_the_folder_again():
    urls = []

    def handle(request):
        urls.append(str(request.url))
        if "old-token" in str(request.url):
            return httpx.Response(410, json={"error": {"code": "SyncStateNotFound"}})
        page = {"value": [{"id": "m1"}], "@odata.deltaLink": f"{GRAPH}/new"}
        return httpx.Response(200, json=page)

    with client_with(handle) as client:
        items, link = client.delta("F-LQA", f"{GRAPH}/users/x/messages/delta?$deltatoken=old-token")
    assert [i["id"] for i in items] == ["m1"] and link == f"{GRAPH}/new"
    assert len(urls) == 2 and "/mailFolders/F-LQA/messages/delta" in urls[1]


def test_a_410_without_a_saved_link_is_an_error():
    def handle(request):
        return httpx.Response(410)

    with client_with(handle) as client, pytest.raises(EmailError) as error:
        client.delta("F-LQA", None)
    assert error.value.status == 410


def test_a_link_outside_graph_is_never_followed():
    with (
        client_with(lambda r: httpx.Response(200, json={})) as client,
        pytest.raises(EmailError, match="Only Microsoft Graph"),
    ):
        client.delta("F", "https://evil.example.com/steal")


def test_message_text_asks_for_plain_text_of_the_new_part():
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json={"uniqueBody": {"content": "Yes EMI"}, "body": {}})

    with client_with(handle) as client:
        assert client.message_text("m1") == "Yes EMI"
    assert seen[0].headers["Prefer"] == 'outlook.body-content-type="text"'


def test_a_rate_limited_draft_keeps_its_status_so_it_can_be_queued_again():
    with client_with(lambda r: httpx.Response(429)) as client, pytest.raises(EmailError) as error:
        client.create_draft("me@gmail.com", "s", "h")
    assert error.value.kind == "draft_failed" and error.value.status == 429 and error.value.not_sent
