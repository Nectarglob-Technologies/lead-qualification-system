"""Telling bounces from replies, and keeping only the student's new text."""

import pytest

from app.integrations.email import mailbox


@pytest.mark.parametrize(
    ("sender", "subject", "bounce"),
    [
        ("postmaster@outlook.com", "Undeliverable: [Yangpoo #K7Q2X9] x", True),
        ("MicrosoftExchange329e71ec88ae4615bbc36ab6ce41109e@yangpoo.com", "x", True),
        ("mailer-daemon@googlemail.com", "Delivery Status Notification (Failure)", True),
        ("someone@gmail.com", "Undeliverable: [Yangpoo #K7Q2X9] x", True),
        ("asha@gmail.com", "RE: [Yangpoo #K7Q2X9] Your enquiry", False),
        ("asha@gmail.com", "RE: why was my email undeliverable?", False),
    ],
)
def test_is_bounce(sender, subject, bounce):
    assert mailbox.is_bounce(sender, subject) is bounce


def test_new_text_stops_at_the_quoted_email():
    text = "Yes, EMI works for me.\r\n\r\nAsha\r\nFrom: Yangpoo Admissions\r\nSent: Monday\r\n> Hi"
    assert mailbox.new_text(text) == "Yes, EMI works for me.\n\nAsha"
    gmail = "Sure\n\nOn Tue, 25 Nov 2026 at 10:00, Yangpoo <a@b.com> wrote:\n> old"
    assert mailbox.new_text(gmail) == "Sure"
    assert mailbox.new_text("> only quoted") == ""
    assert len(mailbox.new_text("x" * 10000)) == mailbox.MAX_REPLY_CHARS
