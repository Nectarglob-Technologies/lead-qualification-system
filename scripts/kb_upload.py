"""Upload a document to the knowledge base (Step 15), or add all sample documents.

Run with:  scripts\\kb_upload.ps1 fees.docx --programme NVU-OMBA
           scripts\\kb_upload.ps1 file.pdf --title "Brochure" --valid-until 2027-06-30
           scripts\\kb_upload.ps1 new_fees.pdf --replaces 7        (archives document #7)
           scripts\\kb_upload.ps1 --samples                        (all of docs\\kb_samples)

Uses AI_PROVIDER from .env for the embeddings (fake = offline). Saves to the database.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

SAMPLES = ROOT / "docs" / "kb_samples"
# file, title, programme, valid until
SAMPLE_SET = [
    (
        "nvu_online_mba_fees_2027.docx",
        "NVU Online MBA - fees, EMI and scholarships 2027",
        "NVU-OMBA",
        "2027-12-31",
    ),
    ("nvu_online_mba_brochure.pdf", "NVU Online MBA - programme brochure", "NVU-OMBA", None),
    ("admissions_faq.csv", "Admissions FAQ (all programmes)", None, None),
    (
        "nvu_pgc_hrm_overview.md",
        "NVU PG Certificate in HR Management - overview",
        "NVU-PGC-HRM",
        None,
    ),
    (
        "nvu_online_mba_fees_2025_old.md",
        "NVU Online MBA - fees 2025 (expired)",
        "NVU-OMBA",
        "2025-12-31",
    ),
]


def parse_date(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def print_result(doc, report) -> None:
    tag = "[ OK ]" if doc.status == "active" else "[FAIL]"
    print(
        f"{tag} #{doc.id} {doc.title}: {doc.status}, {report.pieces} pieces"
        + (f", {report.embedding_model}" if report.embedding_model else "")
    )
    for warning in report.warnings:
        print(f"       note: {warning}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kb_upload", description=__doc__.splitlines()[0])
    parser.add_argument("file", nargs="?", help="PDF, .docx, .txt, .md, or FAQ .csv/.xlsx")
    parser.add_argument("--samples", action="store_true", help="upload all sample documents")
    parser.add_argument("--title")
    parser.add_argument("--programme", help="programme code; empty = general")
    parser.add_argument("--language", default="en")
    parser.add_argument("--valid-until", help="YYYY-MM-DD")
    parser.add_argument("--replaces", type=int, help="document id to archive when done")
    parser.add_argument("--actor", help="email of the admin/manager recorded in the audit log")
    args = parser.parse_args(argv)
    if bool(args.file) == bool(args.samples):
        parser.error("give a file or --samples")

    from app.ai.gateway import build_gateway
    from app.core.config import get_settings
    from app.core.errors import AppError, ConflictError
    from app.core.logging import setup_logging
    from app.db.session import get_sessionmaker
    from app.services import kb_service
    from app.services.auth_service import find_user_by_email

    settings = get_settings()
    setup_logging(settings)
    gateway = build_gateway(settings)
    jobs = (
        [(SAMPLES / f, t, p, parse_date(v)) for f, t, p, v in SAMPLE_SET]
        if args.samples
        else [(Path(args.file), args.title, args.programme, parse_date(args.valid_until))]
    )
    session = get_sessionmaker()()
    failures = 0
    try:
        actor = None
        if args.actor:
            actor = find_user_by_email(session, args.actor)
            if actor is None or actor.role not in ("admin", "manager") or not actor.is_active:
                print(f"[FAIL] {args.actor} is not an active admin or manager.")
                return 1
        print(f"Knowledge base upload (embeddings: {settings.ai_provider})")
        print("-" * 60)
        for path, title, programme, valid_until in jobs:
            if not path.is_file():
                print(f"[FAIL] File not found: {path}")
                failures += 1
                continue
            try:
                doc, report = kb_service.upload_document(
                    session,
                    path.read_bytes(),
                    path.name,
                    gateway=gateway,
                    settings=settings,
                    title=title,
                    programme_code=programme,
                    language=args.language,
                    valid_until=valid_until,
                    replaces_id=args.replaces,
                    actor=actor,
                )
                session.commit()
            except ConflictError as error:  # same file already there: nothing to do
                session.rollback()
                print(f"[ -- ] {path.name}: {error.message}")
                continue
            except AppError as error:
                session.rollback()
                print(f"[FAIL] {path.name}: {error.message}")
                failures += 1
                continue
            print_result(doc, report)
            failures += doc.status != "active"
    finally:
        session.close()
    print("-" * 60)
    print("Done." if not failures else f"{failures} file(s) not uploaded.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
