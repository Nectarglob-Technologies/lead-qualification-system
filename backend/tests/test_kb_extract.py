"""Knowledge base, reading files (Step 15): every supported type, and clear refusals."""

import io
from pathlib import Path

import pytest

from app.services.kb_extract import KbFileError, extract

SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "kb_samples"


def sample(name):
    return extract((SAMPLES / name).read_bytes(), name)


def test_word_headings_become_sections_and_tables_are_kept():
    result = sample("nvu_online_mba_fees_2027.docx")
    assert result.file_type == "docx"
    sections = {b.section for b in result.blocks}
    assert {"Programme fee", "EMI options", "Scholarships", "Refund policy"} <= sections
    table = next(b for b in result.blocks if b.kind == "table")
    assert table.section == "Programme fee"
    assert "Monthly EMI | from ₹6,700 per month for 24 months" in table.text


def test_pdf_keeps_page_numbers_and_finds_headings():
    result = sample("nvu_online_mba_brochure.pdf")
    assert result.file_type == "pdf" and result.pages == 2
    by_section = {b.section: b for b in result.blocks}
    assert by_section["Specialisations"].page == 1
    assert by_section["Eligibility"].page == 2
    assert "50% marks" in by_section["Eligibility"].text
    assert "Intakes and admission" in by_section


def test_markdown_headings():
    result = sample("nvu_pgc_hrm_overview.md")
    fees = next(b for b in result.blocks if b.section == "Fees")
    assert "₹60,000" in fees.text and "₹5,000 per month" in fees.text


def test_faq_rows_become_question_answer_blocks():
    result = sample("admissions_faq.csv")
    assert result.file_type == "faq" and len(result.blocks) == 11
    first = result.blocks[0]
    assert first.kind == "faq" and first.text.startswith("Q: What documents do I need")
    assert "\nA: " in first.text and first.section == "What documents do I need for admission?"
    assert any("skipped" in w for w in result.warnings)
    assert any("Kya EMI" in b.text for b in result.blocks)  # Hinglish kept as written


def test_faq_from_excel():
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(["Sawal", "Jawab"])
    book.active.append(["Fees kitni hai?", "Online MBA ki fees ₹1,60,000 hai."])
    buffer = io.BytesIO()
    book.save(buffer)
    result = extract(buffer.getvalue(), "faq.xlsx")
    assert result.blocks[0].text == "Q: Fees kitni hai?\nA: Online MBA ki fees ₹1,60,000 hai."


def test_faq_needs_question_and_answer_columns():
    with pytest.raises(KbFileError, match="Question.*Answer"):
        extract(b"Name,Phone\nPriya,98201\n", "contacts.csv")


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("old.doc", "save it as .docx"),
        ("slides.pptx", "not supported"),
        ("noextension", "not supported"),
    ],
)
def test_unsupported_types(name, words):
    with pytest.raises(KbFileError, match=words):
        extract(b"something", name)


def test_empty_file():
    with pytest.raises(KbFileError, match="empty"):
        extract(b"", "a.pdf")


def _blank_pdf(pages=1, password=None) -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    if password:
        writer.encrypt(password)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_scanned_pdf_is_refused_clearly():
    with pytest.raises(KbFileError, match="scanned PDF"):
        extract(_blank_pdf(2), "scan.pdf")


def test_too_many_pages():
    with pytest.raises(KbFileError, match="limit is 3"):
        extract(_blank_pdf(4), "big.pdf", max_pages=3)


def test_password_protected_pdf():
    with pytest.raises(KbFileError, match="password"):
        extract(_blank_pdf(1, password="secret"), "locked.pdf")


def test_broken_files():
    with pytest.raises(KbFileError, match="cannot be read"):
        extract(b"%PDF-1.4 not really", "broken.pdf")
    with pytest.raises(KbFileError, match="really a .docx"):
        extract(b"not a zip", "broken.docx")


def test_text_in_windows_encoding():
    result = extract("Café fees – ₹".encode("cp1252", errors="replace"), "notes.txt")
    assert result.blocks[0].text.startswith("Café fees")


def test_word_file_without_text():
    import docx

    buffer = io.BytesIO()
    docx.Document().save(buffer)
    with pytest.raises(KbFileError, match="No text"):
        extract(buffer.getvalue(), "empty.docx")
