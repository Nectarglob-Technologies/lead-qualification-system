"""Template -> subject, HTML and text."""

from app.integrations.email import render

ARGS = dict(
    tag="Yangpoo",
    ref="K7Q2X9",
    first_name="Asha",
    programme="Online MBA",
    chat_href="http://127.0.0.1:8000/e/c/CLICK",
    chat_target="https://wa.me/919876543210?text=hi",
    unsubscribe_href="http://127.0.0.1:8000/e/u/UNSUB",
    open_href="http://127.0.0.1:8000/e/o/OPEN",
    sender_name="Yangpoo Admissions",
)


def test_subject_has_tag_and_ref_and_variables_are_filled():
    out = render.render(subject="Your {{programme}} enquiry", body="Hi {{first_name}}", **ARGS)
    assert out.subject == "[Yangpoo #K7Q2X9] Your Online MBA enquiry"
    assert "<p>Hi Asha</p>" in out.html


def test_button_where_chat_link_stands_else_at_the_end():
    placed = render.render(subject="s", body="Hi\n\n{{chat_link}}\n\nThanks", **ARGS)
    assert placed.html.index("Chat on WhatsApp") < placed.html.index("Thanks")
    assert 'href="http://127.0.0.1:8000/e/c/CLICK"' in placed.html
    assert placed.text.splitlines()[2] == "Chat on WhatsApp: https://wa.me/919876543210?text=hi"
    appended = render.render(subject="s", body="Hi\n\nThanks", **ARGS)
    assert appended.html.index("Thanks") < appended.html.index("Chat on WhatsApp")


def test_every_email_has_unsubscribe_and_student_data_is_escaped():
    args = {**ARGS, "first_name": "<script>x</script>"}
    out = render.render(subject="s", body="Hi {{first_name}}", **args)
    assert "<script>" not in out.html and "&lt;script&gt;" in out.html
    assert 'href="http://127.0.0.1:8000/e/u/UNSUB"' in out.html and "Unsubscribe" in out.html
    assert 'src="http://127.0.0.1:8000/e/o/OPEN"' in out.html


def test_unknown_variables_are_reported():
    assert render.unknown_variables("Hi {{first_name}} {{fee}}", "{{city}}") == ["city", "fee"]
    assert render.unknown_variables("{{ chat_link }} {{programme}}") == []
