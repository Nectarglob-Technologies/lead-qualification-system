"""Knowledge base, the word part of the search (Step 15)."""

import pytest

from app.services.kb_words import keyword_query, vector_literal


@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("online MBA fees and EMI", "online or mba or fees or emi"),
        ("What are the fees for the Online MBA?", "fees or online or mba"),
        ("MBA ki fees kitni hai?", "mba or fees"),
        ("kya EMI milega", "emi or milega"),
        ("Is the degree UGC-DEB approved?", "degree or ugc or deb or approved"),
        ("₹1,60,000 fees", "1 or 60 or 000 or fees"),
        ("fees fees FEES", "fees"),
        ("ऑनलाइन एमबीए फीस", "ऑनलाइन or एमबीए or फीस"),
    ],
)
def test_filler_words_are_dropped_and_words_are_ored(question, words):
    assert keyword_query(question) == words


def test_only_filler_words_still_searches_something():
    assert keyword_query("what is it") == "what or is or it"


def test_no_operators_or_symbols_reach_the_database():
    query = keyword_query('fees" OR 1=1; -- drop')
    assert all(ch.isalnum() or ch == " " for ch in query)


def test_long_questions_are_limited():
    question = " ".join(f"term{i}" for i in range(40))
    assert keyword_query(question).count(" or ") == 15


def test_vector_literal():
    assert vector_literal([0.5, -0.25, 1e-9]) == "[0.5,-0.25,1e-09]"
