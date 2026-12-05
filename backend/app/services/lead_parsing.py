"""Reading lead files and cleaning single values (Steps 11-12). No database access here.

headers, rows = read_table(content, "leads.xlsx")      CSV (UTF-8 or Windows) or Excel
mapping = suggest_mapping(headers)                     {"Mobile No": "phone", ...}
values, issues = map_row(row, mapping)                 cleaned values + problems found
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from app.services import lead_rules as R

_NON_ALNUM = re.compile(r"[^a-z0-9]")
_SPACES = re.compile(r"\s+")
_EMAIL = re.compile(r"^[a-z0-9._%+'-]+@([a-z0-9-]+\.)+[a-z]{2,}$")
_YES = {"yes", "y", "true", "1", "agreed", "opted in", "opt in", "optin", "granted", "x", "✓"}
_NO = {"no", "n", "false", "0", "declined", "opted out", "withdrawn"}


class ImportFileError(ValueError):
    """The file as a whole cannot be read."""


# ---------------------------------------------------------------------------
# Reading CSV / Excel
# ---------------------------------------------------------------------------
def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return (
            value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat()
        )
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # Excel stores 9876543210 as 9876543210.0
    return str(value).strip()


def read_table(
    content: bytes, file_name: str, sheet: str | None = None
) -> tuple[list[str], list[tuple[int, dict[str, str]]], list[str]]:
    """(headers, [(line, {header: text})], warnings). Blank rows are skipped."""
    if len(content) > R.MAX_FILE_BYTES:
        raise ImportFileError(f"The file is larger than {R.MAX_FILE_BYTES // 1_000_000} MB.")
    if not content.strip():
        raise ImportFileError("The file is empty.")
    name = file_name.lower()
    if name.endswith((".xlsx", ".xlsm")):
        grid, warnings = _read_excel(content, sheet)
    elif name.endswith(".xls"):
        raise ImportFileError("Old .xls files are not supported: save it as .xlsx or CSV UTF-8.")
    else:
        grid, warnings = _read_csv(content)
    if not grid:
        raise ImportFileError("The file has no header row.")
    headers = [_SPACES.sub(" ", h).strip() for h in grid[0]]
    if not any(headers):
        raise ImportFileError("The header row is empty.")
    named = [h for h in headers if h]
    duplicates = sorted({h for h in named if named.count(h) > 1})
    if duplicates:
        raise ImportFileError(f"Columns appear twice: {', '.join(duplicates)}.")
    rows: list[tuple[int, dict[str, str]]] = []
    for line, cells in grid[1:]:
        if not any(c.strip() for c in cells):
            continue
        if len(rows) >= R.MAX_ROWS:
            raise ImportFileError(f"The file has more than {R.MAX_ROWS} rows.")
        padded = list(cells) + [""] * (len(headers) - len(cells))
        rows.append((line, {h: padded[i].strip() for i, h in enumerate(headers) if h}))
    return headers, rows, warnings


def _read_csv(content: bytes) -> tuple[list, list[str]]:
    warnings: list[str] = []
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
        warnings.append("The file is not UTF-8; it was read as a Windows (Excel) file.")
    sample = text[:5000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text, newline=""), dialect)
    grid: list = []
    for cells in reader:
        if not grid:
            grid.append([c.strip() for c in cells])  # header (no line number)
        else:
            grid.append((reader.line_num, [c for c in cells]))
    return grid, warnings


def _read_excel(content: bytes, sheet: str | None) -> tuple[list, list[str]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - installed by setup.ps1
        raise ImportFileError("Excel support is not installed: run scripts\\setup.ps1.") from exc
    try:
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ImportFileError("The Excel file cannot be opened. Is it a real .xlsx file?") from exc
    warnings = []
    if sheet:
        if sheet not in book.sheetnames:
            raise ImportFileError(
                f"No sheet named '{sheet}'. Sheets: {', '.join(book.sheetnames)}."
            )
        ws = book[sheet]
    else:
        ws = book.worksheets[0]
        if len(book.sheetnames) > 1:
            warnings.append(f"Only the first sheet ('{ws.title}') was read.")
    grid: list = []
    for number, values in enumerate(ws.iter_rows(values_only=True), start=1):
        cells = [_cell_text(v) for v in values]
        if not grid:
            if not any(cells):
                continue  # leading blank rows before the header
            grid.append(cells)
        else:
            grid.append((number, cells))
    book.close()
    return grid, warnings


# ---------------------------------------------------------------------------
# Column mapping
# ---------------------------------------------------------------------------
def header_key(header: str) -> str:
    return _NON_ALNUM.sub("", header.lower())


def suggest_mapping(headers: list[str]) -> dict[str, str | None]:
    """{header: lead field or None}. Each field is suggested for at most one header."""
    lookup = {syn: field for field, syns in R.HEADER_SYNONYMS.items() for syn in syns}
    mapping: dict[str, str | None] = {}
    used: set[str] = set()
    for header in headers:
        if not header:
            continue
        field = lookup.get(header_key(header))
        if field is None:
            field = header_key(header) if header_key(header) in R.LEAD_FIELDS else None
        if field in used:
            field = None
        mapping[header] = field
        if field:
            used.add(field)
    return mapping


def mapping_problems(mapping: dict[str, str | None], headers: list[str]) -> list[str]:
    problems = []
    unknown_headers = [h for h in mapping if h not in headers]
    if unknown_headers:
        problems.append(f"these columns are not in the file: {', '.join(unknown_headers)}")
    unknown_fields = sorted({f for f in mapping.values() if f and f not in R.LEAD_FIELDS})
    if unknown_fields:
        problems.append(f"unknown lead fields: {', '.join(unknown_fields)}")
    targets = [f for f in mapping.values() if f]
    twice = sorted({f for f in targets if targets.count(f) > 1})
    if twice:
        problems.append(f"these fields are mapped from more than one column: {', '.join(twice)}")
    if "phone" not in targets and "email" not in targets:
        problems.append("map at least a phone or an email column")
    return problems


# ---------------------------------------------------------------------------
# Single values
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PhoneResult:
    e164: str | None
    valid: bool
    line_type: str | None  # mobile | landline | unknown
    issue: str | None = None


def _looks_fake(national: str) -> bool:
    return len(set(national)) == 1 or "12345678" in national or "0000000" in national


def parse_lead_phone(raw: str | None) -> PhoneResult:
    """Indian numbers become +91XXXXXXXXXX (mobiles start 6-9); fake-looking ones are invalid."""
    text = (raw or "").strip()
    if not text:
        return PhoneResult(None, False, None, "missing")
    if re.search(r"[a-z]", text, re.IGNORECASE):
        text = re.split(r"(?i)[a-z]", text, maxsplit=1)[0]  # "98765 43210 ext 2" / "... (home)"
    plus = text.lstrip().startswith("+") or text.lstrip().startswith("00")
    digits = re.sub(r"\D", "", text)
    if text.lstrip().startswith("00"):
        digits = digits[2:]
    if plus and not digits.startswith("91"):
        if 8 <= len(digits) <= 15 and digits[0] != "0":
            return PhoneResult("+" + digits, True, "unknown")
        return PhoneResult(None, False, None, f"'{raw}' is not a valid international number")
    if plus:
        digits = digits[2:]
    else:
        digits = digits.lstrip("0") if len(digits) == 11 else digits
        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
    if len(digits) != 10:
        return PhoneResult(None, False, None, f"'{raw}' does not have 10 digits")
    if _looks_fake(digits) or digits[0] in "01":
        return PhoneResult(None, False, None, f"'{raw}' is not a real Indian number")
    line = "mobile" if digits[0] in "6789" else "landline"
    return PhoneResult("+91" + digits, True, line)


@dataclass(frozen=True)
class EmailResult:
    email: str | None  # kept (lowercase) even when invalid, so it can be fixed later
    valid: bool
    issue: str | None = None
    suggestion: str | None = None


def parse_email(raw: str | None) -> EmailResult:
    text = (raw or "").strip().lower().strip("<>.,;")
    if not text:
        return EmailResult(None, False, "missing")
    if not _EMAIL.match(text) or ".." in text:
        return EmailResult(text, False, f"'{raw}' is not a valid email address")
    domain = text.rsplit("@", 1)[1]
    if domain in R.EMAIL_TYPO_DOMAINS:
        fixed = text.rsplit("@", 1)[0] + "@" + R.EMAIL_TYPO_DOMAINS[domain]
        return EmailResult(text, False, f"possible typo in '{domain}'", fixed)
    if domain in R.DISPOSABLE_EMAIL_DOMAINS:
        return EmailResult(text, False, f"'{domain}' is a throw-away email service")
    return EmailResult(text, True)


_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}


def parse_date(raw: str | None) -> date | None:
    """Indian order first: 21/11/2026, 21-11-26, 21 Nov 2026, Nov 21, 2026, 2026-11-21.
    Raises ValueError for text that is not a date."""
    text = (raw or "").strip().lower()
    if not text:
        return None
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text).replace(",", " ")
    text = re.sub(r"[t ]\d{1,2}:\d{2}(:\d{2})?(\.\d+)?([+-]\d{2}:?\d{2}|z)?$", "", text).strip()
    if re.fullmatch(r"\d{5}(\.\d+)?", text):  # Excel serial number
        return date(1899, 12, 30) + timedelta(days=int(float(text)))
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})", text)
    if m:
        year = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return date(year, int(m[2]), int(m[1]))
    m = re.fullmatch(r"(\d{1,2})[\s-]+([a-z]{3})[a-z]*[\s-]+(\d{2}|\d{4})", text)
    if m and m[2] in _MONTHS:
        year = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return date(year, _MONTHS[m[2]], int(m[1]))
    m = re.fullmatch(r"([a-z]{3})[a-z]*\s+(\d{1,2})\s+(\d{4})", text)
    if m and m[1] in _MONTHS:
        return date(int(m[3]), _MONTHS[m[1]], int(m[2]))
    raise ValueError(f"'{raw}' is not a date")


def parse_yes_no(raw: str | None) -> bool | None:
    text = (raw or "").strip().lower()
    if not text:
        return None
    if text in _YES:
        return True
    if text in _NO:
        return False
    raise ValueError(f"'{raw}' is not yes or no")


def clean_name(raw: str | None) -> str | None:
    text = _SPACES.sub(" ", (raw or "").strip())
    if not text:
        return None
    return text.title() if text.isupper() or text.islower() else text


# ---------------------------------------------------------------------------
# One row
# ---------------------------------------------------------------------------
@dataclass
class MappedRow:
    values: dict[str, Any]
    warnings: list[str]
    reject: str | None = None  # reason the row cannot become a lead


def map_row(row: dict[str, str], mapping: dict[str, str | None]) -> MappedRow:
    raw = {field: row.get(header, "") for header, field in mapping.items() if field}
    values: dict[str, Any] = {}
    warnings: list[str] = []

    first, last = clean_name(raw.get("first_name")), clean_name(raw.get("last_name"))
    full = clean_name(raw.get("full_name")) or (" ".join(p for p in (first, last) if p) or None)
    values["full_name"] = full
    values["first_name"] = first or (full.split(" ")[0] if full else None)

    phone = parse_lead_phone(raw.get("phone"))
    values["phone"] = phone
    if raw.get("phone") and not phone.valid:
        warnings.append(f"phone: {phone.issue}")
    alt = parse_lead_phone(raw.get("alt_phone")) if raw.get("alt_phone") else None
    values["alt_phone_e164"] = alt.e164 if alt and alt.valid else None
    email = parse_email(raw.get("email"))
    values["email"] = email
    if raw.get("email") and not email.valid:
        warnings.append(f"email: {email.issue}")

    for field in (
        "crm_lead_id",
        "city",
        "state",
        "lead_source",
        "source_campaign",
        "course_enquired",
        "crm_status",
        "last_disposition",
        "counsellor_name",
    ):
        text = _SPACES.sub(" ", raw.get(field, "") or "").strip()
        values[field] = text or None
    values["notes"] = (raw.get("notes") or "").strip() or None
    language = (raw.get("preferred_language") or "").strip().lower()
    values["preferred_language"] = {"english": "en", "hindi": "hi"}.get(language, language or None)

    for field in ("enquiry_date", "last_disposition_date", "next_callback"):
        try:
            values[field] = parse_date(raw.get(field))
        except ValueError as error:
            values[field] = None
            warnings.append(f"{field}: {error}")
    for field in ("consent", "whatsapp_optin", "opt_out"):
        try:
            values[field] = parse_yes_no(raw.get(field))
        except ValueError as error:
            values[field] = None
            warnings.append(f"{field}: {error}")

    reject = None
    if not raw.get("phone") and not raw.get("email"):
        reject = "no phone and no email"
    return MappedRow(values, warnings, reject)
