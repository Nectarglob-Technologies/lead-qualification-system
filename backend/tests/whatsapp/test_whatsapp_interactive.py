"""The agent's quick replies as WhatsApp buttons, a list, or a numbered text."""

from app.integrations.whatsapp import interactive as I


def test_no_options_is_plain_text():
    out = I.build("Hello", None)
    assert out.kind == "text" and out.text == "Hello" and out.interactive is None


def test_up_to_three_short_options_are_buttons_with_the_option_as_id():
    out = I.build("Still interested?", ["Yes", "Not right now", "Stop messages"])
    assert out.kind == "buttons"
    buttons = out.interactive["action"]["buttons"]
    assert [b["reply"]["id"] for b in buttons] == ["Yes", "Not right now", "Stop messages"]
    assert all(len(b["reply"]["title"]) <= 20 for b in buttons)
    assert out.interactive["body"]["text"] == "Still interested?"
    # the agent's real opener has a 21-character option: a list, never a cut-off title
    opener = I.build("Hi", ["Yes, still interested", "Not right now", "Stop messages"])
    assert opener.kind == "list"


def test_four_to_ten_options_or_long_titles_become_a_list():
    out = I.build("Highest qualification?", ["12th", "Graduate", "Postgraduate", "Diploma"])
    assert out.kind == "list"
    rows = out.interactive["action"]["sections"][0]["rows"]
    assert [r["id"] for r in rows] == ["12th", "Graduate", "Postgraduate", "Diploma"]
    assert out.interactive["action"]["button"] == "Choose"
    long = I.build("Start?", ["Within 3 months please", "Later"])  # 22 chars: too long for a button
    assert long.kind == "list"


def test_too_long_or_too_many_options_become_a_numbered_text():
    options = ["Programme and specialisation known", "Only the course type", "Not sure yet"]
    out = I.build("How clear is your choice?", options)
    assert out.kind == "text" and out.interactive is None
    assert out.text.splitlines()[-3:] == [f"{i}. {o}" for i, o in enumerate(options, 1)]
    assert "Reply with a number:" in out.text
    assert out.numbered == tuple(options)
    many = I.build("Pick", [f"Option {i}" for i in range(11)])
    assert many.kind == "text" and len(many.numbered) == 11


def test_duplicates_and_blanks_are_dropped():
    out = I.build("Pick", ["Yes", "Yes", " ", "No"])
    assert [b["reply"]["id"] for b in out.interactive["action"]["buttons"]] == ["Yes", "No"]


def test_long_body_falls_back_to_numbered_text():
    out = I.build("x" * 1100, ["Yes", "No"])
    assert out.kind == "text" and out.numbered == ("Yes", "No")


def test_a_number_reply_maps_to_the_option():
    numbered = ("A", "B", "C")
    assert I.option_for_number("2", numbered) == "B"
    assert I.option_for_number(" 3. ", numbered) == "C"
    assert I.option_for_number("4", numbered) is None
    assert I.option_for_number("0", numbered) is None
    assert I.option_for_number("two", numbered) is None
    assert I.option_for_number("2", ()) is None
