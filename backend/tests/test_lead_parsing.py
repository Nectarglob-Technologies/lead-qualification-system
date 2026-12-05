"""Lead files and single values (Steps 11-12), no database."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import pytest

from app.services import lead_parsing as p

SAMPLE = Path(__file__).resolve().parents[2] / "docs" / "sample_leads.csv"


@pytest.mark.parametrize(
    ("raw", "e164", "line"),
    [
        ("098765 43210", "+919876543210", "mobile"),
        ("+91-98765-43210", "+919876543210", "mobile"),
        ("919876543210", "+919876543210", "mobile"),
        ("(+91) 98765 43210", "+919876543210", "mobile"),
        ("0091 98765 43210", "+919876543210", "mobile"),
        ("98765 43210 (home)", "+919876543210", "mobile"),
        ("22 2345 6789", "+912223456789", "landline"),
        ("+44 20 7946 0958", "+442079460958", "unknown"),
    ],
)
def test_valid_phones(raw, e164, line):
    result = p.parse_lead_phone(raw)
    assert (result.e164, result.valid, result.line_type) == (e164, True, line)


@pytest.mark.parametrize("raw", ["+91 12345 67890", "12345", "9999999999", "0123456789", ""])
def test_invalid_phones(raw):
    assert not p.parse_lead_phone(raw).valid


def test_emails():
    typo = p.parse_email("Rahul@GMIAL.com")
    assert (typo.email, typo.valid, typo.suggestion) == (
        "rahul@gmial.com",
        False,
        "rahul@gmail.com",
    )
    assert p.parse_email(" Priya.K@Gmail.com ").valid
    assert not p.parse_email("bad@").valid
    assert not p.parse_email("x@mailinator.com").valid
    assert p.parse_email("").email is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("21/11/2026", date(2026, 11, 21)),
        ("21-11-26", date(2026, 11, 21)),
        ("2026-11-21", date(2026, 11, 21)),
        ("21 Nov 2026", date(2026, 11, 21)),
        ("Nov 21, 2026", date(2026, 11, 21)),
        ("20th October 2026", date(2026, 10, 20)),
        ("21.03.2026", date(2026, 3, 21)),
        ("2026-03-21 10:15:00", date(2026, 3, 21)),
        ("45981", date(2025, 11, 20)),  # Excel serial number
        ("", None),
    ],
)
def test_dates(raw, expected):
    assert p.parse_date(raw) == expected


def test_bad_values_raise():
    with pytest.raises(ValueError):
        p.parse_date("soon")
    with pytest.raises(ValueError):
        p.parse_yes_no("maybe")
    assert p.parse_yes_no("Y") is True and p.parse_yes_no("no") is False


def test_suggested_mapping():
    headers = [
        "Lead ID",
        "Student Name",
        "Mobile No.",
        "Email ID",
        "Course Interested",
        "Lead Source",
        "Created On",
        "Disposition",
        "Remarks",
        "Colour",
        "Mobile",
    ]
    mapping = p.suggest_mapping(headers)
    assert mapping["Mobile No."] == "phone" and mapping["Mobile"] is None  # each field once
    assert mapping["Remarks"] == "notes" and mapping["Colour"] is None
    assert mapping["Created On"] == "enquiry_date"


def test_mapping_problems():
    problems = p.mapping_problems({"Name": "full_name", "Mobile": "full_name"}, ["Name", "Mobile"])
    assert any("more than one column" in x for x in problems)
    assert any("phone or an email" in x for x in problems)
    assert p.mapping_problems({"X": "phone"}, ["Y"])  # column not in the file


def test_csv_with_semicolons_blank_rows_and_bom():
    content = "﻿Name;Mobile;Email\nPriya;98765 43210;p@x.com\n\n;;\nRahul;98111 22222;\n"
    headers, rows, warnings = p.read_table(content.encode(), "a.csv")
    assert headers == ["Name", "Mobile", "Email"] and warnings == []
    assert [line for line, _ in rows] == [2, 5]


def test_windows_csv_is_read_with_a_warning():
    headers, rows, warnings = p.read_table("Name,City\nJosé,Pune\n".encode("cp1252"), "w.csv")
    assert rows[0][1]["Name"] == "José" and warnings


def test_excel_file():
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Name", "Mobile", "Created On"])
    sheet.append(["Priya", 9876543210, date(2026, 9, 20)])
    sheet.append([None, None, None])
    sheet.append(["Rahul", "98111 22222", "21/03/2026"])
    buffer = io.BytesIO()
    book.save(buffer)
    headers, rows, _ = p.read_table(buffer.getvalue(), "leads.xlsx")
    assert headers == ["Name", "Mobile", "Created On"]
    assert rows[0][1] == {"Name": "Priya", "Mobile": "9876543210", "Created On": "2026-09-20"}
    assert len(rows) == 2


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "empty"),
        (b"Name,Name\nA,B\n", "twice"),
        (b"x" * (p.R.MAX_FILE_BYTES + 1), "larger than"),
    ],
)
def test_unreadable_files(content, message):
    with pytest.raises(p.ImportFileError, match=message):
        p.read_table(content, "f.csv")


def test_old_excel_is_refused():
    with pytest.raises(p.ImportFileError, match="xls"):
        p.read_table(b"\xd0\xcf\x11\xe0", "old.xls")


def test_map_row():
    row = {
        "Name": "PRIYA SHARMA",
        "Mobile": "098765 43210",
        "Email": "Priya@GMIAL.com",
        "Date": "bad",
        "DND": "Yes",
    }
    mapping = {
        "Name": "full_name",
        "Mobile": "phone",
        "Email": "email",
        "Date": "enquiry_date",
        "DND": "opt_out",
    }
    mapped = p.map_row(row, mapping)
    assert (mapped.values["full_name"], mapped.values["first_name"]) == ("Priya Sharma", "Priya")
    assert mapped.values["phone"].e164 == "+919876543210"
    assert mapped.values["opt_out"] is True
    assert any("gmial" in w for w in mapped.warnings) and any(
        "enquiry_date" in w for w in mapped.warnings
    )
    assert p.map_row({"Name": "X"}, {"Name": "full_name"}).reject == "no phone and no email"


def test_sample_file_reads():
    headers, rows, _ = p.read_table(SAMPLE.read_bytes(), "sample_leads.csv")
    mapping = p.suggest_mapping(headers)
    assert p.mapping_problems({h: f for h, f in mapping.items() if f}, headers) == []
    assert len(rows) == 54
    assert mapping["DND"] == "opt_out" and mapping["Next Callback"] == "next_callback"
