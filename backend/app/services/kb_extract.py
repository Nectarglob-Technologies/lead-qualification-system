"""Text out of knowledge-base files (Step 15).

    PDF           text page by page (page numbers kept); short title-like lines become sections
    Word (.docx)  paragraphs and tables in order; Heading/Title styles become sections
    .txt / .md    paragraphs; Markdown '#' headings become sections
    FAQ .csv/.xlsx  one block per row: the question and its answer (never split later)

Refused with a clear message (KbFileError): old .doc, other types, empty files, scanned PDFs
(no text layer), password-protected PDFs, more pages than KB_MAX_PAGES, FAQ files without a
question and an answer column. The FAQ file is read with the lead import's reader
(lead_parsing.read_table), so delimiters, encodings and Excel work the same way.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import PurePath

from app.services.lead_parsing import ImportFileError, header_key, read_table

TEXT_TYPES = {".txt", ".md", ".markdown"}
FAQ_TYPES = {".csv", ".xlsx"}
SUPPORTED = {".pdf", ".docx", *TEXT_TYPES, *FAQ_TYPES}
MIN_TEXT_PER_PAGE = 20  # characters; less on every page = probably a scanned PDF

QUESTION_HEADERS = {"question", "questions", "q", "query", "faq", "prashn", "sawal"}
ANSWER_HEADERS = {"answer", "answers", "a", "reply", "response", "uttar", "jawab"}

_SPACES = re.compile(r"[ \t ]+")
_MD_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")


class KbFileError(ValueError):
    """The file cannot be used; the message says why and what to do."""


@dataclass
class Block:
    text: str
    page: int | None = None
    section: str | None = None
    kind: str = "text"  # text | faq | table


@dataclass
class Extracted:
    file_type: str  # pdf | docx | text | faq
    blocks: list[Block] = field(default_factory=list)
    pages: int | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def characters(self) -> int:
        return sum(len(b.text) for b in self.blocks)


def extension(file_name: str) -> str:
    return PurePath(file_name or "").suffix.lower()


def clean(text: str) -> str:
    """Tidy spaces inside lines; keep line breaks; drop empty lines at both ends."""
    lines = [_SPACES.sub(" ", line).strip() for line in (text or "").replace("\r", "").split("\n")]
    return "\n".join(lines).strip()


def extract(content: bytes, file_name: str, *, max_pages: int = 300) -> Extracted:
    ext = extension(file_name)
    if not content:
        raise KbFileError("The file is empty.")
    if ext == ".doc":
        raise KbFileError(
            "Old Word files (.doc) are not supported: save it as .docx and upload again."
        )
    if ext not in SUPPORTED:
        raise KbFileError(
            f"'{ext or 'no extension'}' files are not supported. Use PDF, Word (.docx), "
            ".txt / .md, or an FAQ sheet (.csv / .xlsx with Question and Answer columns)."
        )
    if ext == ".pdf":
        result = _pdf(content, max_pages)
    elif ext == ".docx":
        result = _docx(content)
    elif ext in TEXT_TYPES:
        result = _text(content)
    else:
        result = _faq(content, file_name)
    result.blocks = [b for b in result.blocks if b.text.strip()]
    if not result.blocks:
        raise KbFileError("No text found in the file.")
    return result


# ---------------------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------------------
SMALL_WORDS = {"a", "an", "and", "of", "in", "for", "the", "to", "with", "on", "or", "&", "-"}


def _looks_like_heading(line: str, next_line: str | None) -> bool:
    """A short title-like line followed by longer text: 'Fees', 'EMI options', 'FEE STRUCTURE'."""
    words = line.split()
    if not (1 <= len(words) <= 8) or len(line) > 70 or line[-1] in ".,;!?":
        return False
    if not line[0].isupper() or not any(c.isalpha() for c in line):
        return False
    if next_line is None or len(next_line) <= len(line):
        return False
    title_case = all(
        w[0].isupper() or not w[0].isalpha() or w.lower() in SMALL_WORDS for w in words
    )
    return line.isupper() or line.endswith(":") or title_case or len(words) <= 4


def _split_sections(
    text: str, page: int | None, section: str | None
) -> tuple[list[Block], str | None]:
    """Paragraph blocks of one page; a heading-like line starts a new section."""
    blocks: list[Block] = []
    lines = [line for line in clean(text).split("\n")]
    buffer: list[str] = []

    def flush():
        if buffer:
            blocks.append(Block(" ".join(buffer).strip(), page, section))
            buffer.clear()

    for index, line in enumerate(lines):
        if not line:
            flush()
            continue
        following = next((x for x in lines[index + 1 :] if x), None)
        if _looks_like_heading(line, following):
            flush()
            section = line.rstrip(":").strip()
            continue
        buffer.append(line)
    flush()
    return blocks, section


def _pdf(content: bytes, max_pages: int) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted and not reader.decrypt(""):
            raise KbFileError(
                "The PDF is password-protected: remove the password and upload again."
            )
        pages = reader.pages
        count = len(pages)
    except KbFileError:
        raise
    except (PdfReadError, ValueError, OSError) as error:
        raise KbFileError(f"The PDF cannot be read ({type(error).__name__}).") from None
    if count > max_pages:
        raise KbFileError(f"The PDF has {count} pages; the limit is {max_pages}. Split it.")
    result = Extracted("pdf", pages=count)
    section: str | None = None
    empty_pages = 0
    for number, page in enumerate(pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - a broken page should not lose the others
            text = ""
            result.warnings.append(f"page {number}: text could not be read")
        if len(text.strip()) < MIN_TEXT_PER_PAGE:
            empty_pages += 1
            continue
        blocks, section = _split_sections(text, number, section)
        result.blocks += blocks
    if not result.blocks:
        raise KbFileError(
            "No text found: this looks like a scanned PDF (pictures of pages). Upload a PDF "
            "with selectable text, or the Word file it was made from."
        )
    if empty_pages:
        result.warnings.append(
            f"{empty_pages} of {count} pages had no text (scanned or pictures only); skipped"
        )
    return result


# ---------------------------------------------------------------------------------------
# Word
# ---------------------------------------------------------------------------------------
def _docx(content: bytes) -> Extracted:
    import docx
    from docx.table import Table

    try:
        document = docx.Document(io.BytesIO(content))
    except Exception:  # noqa: BLE001 - python-docx raises several types for broken files
        raise KbFileError("The Word file cannot be read: is it really a .docx?") from None
    result = Extracted("docx")
    section: str | None = None
    buffer: list[str] = []

    def flush():
        if buffer:
            result.blocks.append(Block("\n".join(buffer), None, section))
            buffer.clear()

    items = (
        document.iter_inner_content()
        if hasattr(document, "iter_inner_content")
        else [*document.paragraphs, *document.tables]
    )
    for item in items:
        if isinstance(item, Table):
            flush()
            rows = []
            for row in item.rows:
                cells = []
                for cell in row.cells:
                    text = clean(cell.text).replace("\n", " ")
                    if text and (not cells or cells[-1] != text):  # merged cells repeat
                        cells.append(text)
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                result.blocks.append(Block("\n".join(rows), None, section, "table"))
            continue
        text = clean(item.text)
        style = (getattr(item.style, "name", "") or "").lower()
        if text and (style.startswith("heading") or style == "title"):
            flush()
            section = text
            continue
        if text:
            buffer.append(text)
        else:
            flush()
    flush()
    return result


# ---------------------------------------------------------------------------------------
# Text and Markdown
# ---------------------------------------------------------------------------------------
def decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _text(content: bytes) -> Extracted:
    result = Extracted("text")
    section: str | None = None
    buffer: list[str] = []

    def flush():
        if buffer:
            result.blocks.append(Block("\n".join(buffer), None, section))
            buffer.clear()

    for raw in decode(content).replace("\r", "").split("\n"):
        line = _SPACES.sub(" ", raw).strip()
        heading = _MD_HEADING.match(raw)
        if heading:
            flush()
            section = heading.group(2).strip()
        elif not line:
            flush()
        else:
            buffer.append(line)
    flush()
    return result


# ---------------------------------------------------------------------------------------
# FAQ sheets
# ---------------------------------------------------------------------------------------
def _faq(content: bytes, file_name: str) -> Extracted:
    try:
        headers, rows, warnings = read_table(content, file_name, None)
    except ImportFileError as error:
        raise KbFileError(str(error)) from None
    by_key = {header_key(h): h for h in headers}
    question = next((by_key[k] for k in by_key if k in QUESTION_HEADERS), None)
    answer = next((by_key[k] for k in by_key if k in ANSWER_HEADERS), None)
    if not question or not answer:
        raise KbFileError(
            "An FAQ sheet needs a 'Question' and an 'Answer' column "
            f"(found: {', '.join(headers) or 'no columns'})."
        )
    result = Extracted("faq", warnings=list(warnings))
    skipped = 0
    for _, row in rows:
        q, a = clean(row.get(question, "")), clean(row.get(answer, ""))
        if not q or not a:
            skipped += 1
            continue
        result.blocks.append(Block(f"Q: {q}\nA: {a}", None, q[:200], "faq"))
    if skipped:
        result.warnings.append(f"{skipped} rows without a question or an answer were skipped")
    return result
