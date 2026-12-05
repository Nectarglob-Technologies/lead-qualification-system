from app.integrations.whatsapp.fake import FakeWhatsAppTransport


def test_fake_transport_records_text_and_template_sends_in_memory():
    transport = FakeWhatsAppTransport()
    components = [{"type": "body", "parameters": [{"type": "text", "text": "Priya"}]}]

    text_result = transport.send_text("919876543210", "Hello")
    template_result = transport.send_template(
        "919876543210", "welcome_student", "en", components=components
    )

    assert text_result.provider_message_id.startswith("wamid.fake.")
    assert template_result.provider_message_id.startswith("wamid.fake.")
    assert text_result.provider_message_id != template_result.provider_message_id
    assert [message.message_type for message in transport.sent] == ["text", "template"]
    assert transport.sent[0].text == "Hello"
    assert transport.sent[1].template_name == "welcome_student"
    assert transport.sent[1].components == tuple(components)


def test_fake_transport_does_not_retain_mutable_template_component_objects():
    transport = FakeWhatsAppTransport()
    component = {"type": "body", "parameters": []}
    transport.send_template("919876543210", "welcome_student", "en", components=[component])

    component["type"] = "changed"
    assert transport.sent[0].components[0]["type"] == "body"


def test_fake_can_simulate_failures_in_order():
    import pytest

    from app.integrations.whatsapp.errors import WhatsAppError
    from app.integrations.whatsapp.fake import FakeWhatsAppTransport

    fake = FakeWhatsAppTransport(outcomes=[WhatsAppError("timeout", "lost"), None])
    with pytest.raises(WhatsAppError, match="lost"):
        fake.send_text("+919876543210", "first")
    assert fake.send_text("+919876543210", "second").provider_message_id.startswith("wamid.fake.")
    assert [m.text for m in fake.sent] == ["second"]
    fake.send_interactive("+919876543210", {"type": "button", "body": {"text": "Hi"}})
    assert fake.sent[-1].message_type == "interactive" and fake.sent[-1].text == "Hi"
