"""Knowledge base, cutting into pieces (Step 15)."""

from app.services.kb_chunking import chunk, estimate_tokens
from app.services.kb_extract import Block


def sentences(n, words=12):
    return " ".join(f"Sentence {i} " + "word " * words + "end." for i in range(n))


def test_short_text_is_one_piece():
    pieces = chunk([Block("Fees are ₹1,60,000.", 1, "Fees")])
    assert len(pieces) == 1 and pieces[0].section == "Fees" and pieces[0].page == 1


def test_long_text_is_cut_with_overlap():
    pieces = chunk([Block(sentences(60), 1, "Intro")], size=120, overlap=30)
    assert len(pieces) > 3
    assert all(p.token_count <= 120 for p in pieces)
    for before, after in zip(pieces, pieces[1:], strict=False):
        last_sentence = before.content.split(" end.")[-2].strip() + " end."
        assert last_sentence.split(" ")[1] in after.content  # the border sentence is repeated


def test_no_overlap_when_zero():
    pieces = chunk([Block(sentences(40), None, None)], size=100, overlap=0)
    joined = " ".join(p.content for p in pieces)
    assert joined.count("Sentence 5 ") == 1


def test_sections_are_never_mixed():
    pieces = chunk([Block("About fees.", None, "Fees"), Block("About EMI.", None, "EMI")])
    assert [(p.section, p.content) for p in pieces] == [
        ("Fees", "About fees."),
        ("EMI", "About EMI."),
    ]


def test_blocks_of_one_section_are_joined():
    pieces = chunk([Block("Part one.", 1, "Fees"), Block("Part two.", 2, "Fees")])
    assert len(pieces) == 1 and pieces[0].content == "Part one. Part two." and pieces[0].page == 1


def test_faq_answer_is_never_split():
    long_answer = "Q: Is EMI available?\nA: " + sentences(80)
    pieces = chunk([Block(long_answer, None, "Is EMI available?", "faq")], size=100)
    assert len(pieces) == 1 and pieces[0].kind == "faq" and pieces[0].content == long_answer


def test_small_table_stays_whole_and_big_table_is_cut_by_rows():
    small = Block("Plan | Amount\nFull | ₹1,52,000\nEMI | ₹6,700", None, "Fees", "table")
    assert len(chunk([small], size=100)) == 1
    big = Block(
        "\n".join(f"Row {i} | value {i} | more text here" for i in range(200)),
        None,
        "Fees",
        "table",
    )
    pieces = chunk([big], size=100)
    assert len(pieces) > 1 and all(p.token_count <= 100 for p in pieces)


def test_one_huge_sentence_is_cut_on_words():
    pieces = chunk([Block("word " * 2000, None, None)], size=100, overlap=10)
    assert len(pieces) > 10 and all(p.token_count <= 100 for p in pieces)


def test_estimate():
    assert estimate_tokens("") == 1 and estimate_tokens("x" * 400) == 100
