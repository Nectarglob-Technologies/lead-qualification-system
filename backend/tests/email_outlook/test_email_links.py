"""Signed email links and the lead reference code."""

import uuid

from app.integrations.email import links

SECRET = "s" * 40


def test_tokens_round_trip_and_reject_changes():
    token = links.make_token(SECRET, 42, "click", 1)
    assert links.read_token(SECRET, token) == links.LinkData(42, "click", 1)
    assert (
        links.read_token(SECRET, links.make_token(SECRET, 42, "unsubscribe")).kind == "unsubscribe"
    )
    payload, signature = token.split(".")
    other = links.make_token(SECRET, 43, "click", 1).split(".")[0]
    assert links.read_token(SECRET, f"{other}.{signature}") is None  # other email, old signature
    assert links.read_token("t" * 40, token) is None  # another secret
    assert links.read_token(SECRET, token + "x") is None
    assert links.read_token(SECRET, "nonsense") is None
    assert links.read_token("", token) is None


def test_token_holds_no_address():
    token = links.make_token(SECRET, 7, "click", 0)
    assert "http" not in token and "wa.me" not in token


def test_ref_code_is_stable_readable_and_found_in_text():
    lead = uuid.UUID("a5c1f0e2-0000-4000-8000-000000000001")
    ref = links.ref_code(SECRET, lead)
    assert ref == links.ref_code(SECRET, lead)
    assert ref != links.ref_code(SECRET, uuid.uuid4())
    assert len(ref) == 6 and set(ref) <= set(links.REF_ALPHABET)
    assert not set(ref) & set("01OI")
    assert links.ref_in_text(f"Hi, I'm interested (ref {ref})") == ref
    assert links.ref_in_text(f"hello REF: {ref.lower()} thanks") == ref
    assert links.ref_in_text("no code here") is None
    assert links.ref_in_text(None) is None


def test_ref_in_subject_survives_re_and_fw():
    assert links.ref_in_subject("RE: [Yangpoo #K7Q2X9] Your enquiry", "Yangpoo") == "K7Q2X9"
    assert links.ref_in_subject("FW: re: [yangpoo #k7q2x9] x", "Yangpoo") == "K7Q2X9"
    assert links.ref_in_subject("[Other #K7Q2X9] x", "Yangpoo") is None
    assert links.ref_in_subject("Lunch on Friday?", "Yangpoo") is None


def test_whatsapp_link_and_page_urls():
    link = links.whatsapp_link("+91 98765-43210", "K7Q2X9")
    assert link == "https://wa.me/919876543210?text=Hi%2C%20I%27m%20interested%20%28ref%20K7Q2X9%29"
    assert links.url("http://127.0.0.1:8000/", "unsubscribe", "T") == "http://127.0.0.1:8000/e/u/T"
    assert links.url("https://x.org", "click", "T") == "https://x.org/e/c/T"
