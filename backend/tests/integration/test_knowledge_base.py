"""Step 15 against your real database (rolled back): upload, index, search, filters, versions.

Test documents get a unique tag so they never clash with documents you uploaded yourself
(the database refuses the same file twice), and they belong to a test programme created inside
the rolled-back transaction, so your own documents never change the results.
"""

from __future__ import annotations

import io
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from sqlalchemy import func, select  # noqa: E402

from app.core.errors import BadRequestError, ConflictError  # noqa: E402
from app.models import KbChunk, KbDocument, Programme  # noqa: E402
from app.services import kb_search, kb_service  # noqa: E402

pytestmark = pytest.mark.integration
SAMPLES = Path(__file__).resolve().parents[3] / "docs" / "kb_samples"


@pytest.fixture
def settings(tmp_path):
    from app.core.config import get_settings

    return get_settings().model_copy(
        update={
            "kb_upload_dir": str(tmp_path / "kb"),
            "ai_provider": "fake",
            "ai_daily_budget_inr": None,
        }
    )


@pytest.fixture
def gateway(settings):
    from app.ai.gateway import build_gateway

    return build_gateway(settings)


class MeaningGateway:
    """Real-model stand-in: not 'fake', so the database's hybrid search function is used."""

    def __init__(self, inner):
        self.inner = inner
        self.embed_provider = type("P", (), {"api": "test", "model": "test-embed"})()

    def embed(self, texts, *, purpose="general"):
        from dataclasses import replace

        result = self.inner.embed(texts, purpose=purpose)
        return replace(result, usage=replace(result.usage, api="test", model="test-embed"))


@pytest.fixture
def tag():
    return uuid.uuid4().hex[:8]


@pytest.fixture
def programme(db_session, tag):
    code = f"KBT-{tag.upper()}"
    db_session.add(
        Programme(code=code, name=f"KB test {tag}", university="Test", level="pg", mode="online")
    )
    db_session.flush()
    return code


def tagged_docx(tag: str) -> bytes:
    """The sample fee sheet with one extra line, so its checksum is new."""
    import docx

    document = docx.Document(io.BytesIO((SAMPLES / "nvu_online_mba_fees_2027.docx").read_bytes()))
    document.add_paragraph(f"Reference {tag}")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def tagged_pdf(tag: str) -> bytes:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for page in PdfReader(SAMPLES / "nvu_online_mba_brochure.pdf").pages:
        writer.add_page(page)
    writer.add_metadata({"/Subject": tag})
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def tagged_text(name: str, tag: str) -> bytes:
    return (SAMPLES / name).read_bytes() + f"\n\nReference {tag}\n".encode()


@pytest.fixture
def library(db_session, settings, gateway, programme, tag, make_staff):
    """The sample set, uploaded for the test programme."""
    actor = make_staff("manager")
    common = {"gateway": gateway, "settings": settings, "actor": actor}
    fees, _ = kb_service.upload_document(
        db_session,
        tagged_docx(tag),
        "fees.docx",
        title="Fees 2027",
        programme_code=programme,
        **common,
    )
    brochure, _ = kb_service.upload_document(
        db_session,
        tagged_pdf(tag),
        "brochure.pdf",
        title="Brochure",
        programme_code=programme,
        **common,
    )
    faq, _ = kb_service.upload_document(
        db_session, tagged_text("admissions_faq.csv", tag), "faq.csv", title="FAQ", **common
    )
    old, report = kb_service.upload_document(
        db_session,
        tagged_text("nvu_online_mba_fees_2025_old.md", tag),
        "old.md",
        title="Old fees",
        programme_code=programme,
        valid_until=date(2025, 12, 31),
        **common,
    )
    other, _ = kb_service.upload_document(
        db_session,
        tagged_text("nvu_pgc_hrm_overview.md", tag),
        "hrm.md",
        title="HRM",
        programme_code="NVU-PGC-HRM" if db_session.get(Programme, "NVU-PGC-HRM") else None,
        **common,
    )
    return {
        "fees": fees,
        "brochure": brochure,
        "faq": faq,
        "old": old,
        "other": other,
        "old_report": report,
        "actor": actor,
    }


def ids(result):
    return [hit.document_id for hit in result.hits]


def test_upload_indexes_every_sample(db_session, library, settings):
    for name in ("fees", "brochure", "faq", "old", "other"):
        doc = library[name]
        assert doc.status == "active", (name, doc.error)
        assert kb_service.piece_counts(db_session, [doc.id])[doc.id] > 0
    assert library["faq"].source_type == "faq" and library["fees"].source_type == "upload"
    assert any("in the past" in w for w in library["old_report"].warnings)
    piece = db_session.scalars(
        select(KbChunk)
        .where(KbChunk.document_id == library["brochure"].id)
        .order_by(KbChunk.chunk_no)
    ).first()
    assert piece.page_no == 1 and piece.embedding_model == "fake:fake"
    assert piece.embedding is not None and len(piece.embedding) == 1536
    assert kb_service.read_original(settings, library["fees"]) is not None  # original kept


def test_roadmap_check_fees_and_emi_comes_first(db_session, library, gateway, programme):
    result = kb_search.search(
        db_session, gateway, "online MBA fees and EMI", programme_code=programme
    )
    assert result.mode == "words" and result.words == "online or mba or fees or emi"
    top = result.hits[0]
    assert top.document_id == library["fees"].id
    assert "EMI" in top.content and "6,700" in top.content


def test_hybrid_search_through_the_database_function(db_session, library, gateway, programme):
    meaning = MeaningGateway(gateway)
    result = kb_search.search(
        db_session, meaning, "online MBA fees and EMI", programme_code=programme, limit=10
    )
    assert result.mode == "hybrid"
    assert library["fees"].id in ids(result)
    assert library["old"].id not in ids(result)  # expired
    assert any("another model" in w for w in result.warnings)  # pieces were embedded with fake


def test_programme_filter_keeps_general_documents(db_session, library, gateway, programme):
    result = kb_search.search(db_session, gateway, "EMI", programme_code=programme, limit=20)
    found = set(ids(result))
    assert library["fees"].id in found and library["faq"].id in found  # programme + general
    if library["other"].programme_code:
        assert library["other"].id not in found  # another programme


def test_expired_and_archived_documents_are_never_returned(db_session, library, gateway, programme):
    query = "programme fee 2025 EMI"
    assert library["old"].id not in ids(
        kb_search.search(db_session, gateway, query, programme_code=programme, limit=20)
    )
    kb_service.set_archived(db_session, library["fees"].id, True)
    result = kb_search.search(
        db_session, gateway, "online MBA fees and EMI", programme_code=programme, limit=20
    )
    assert library["fees"].id not in ids(result)
    kb_service.set_archived(db_session, library["fees"].id, False)
    assert library["fees"].id in ids(
        kb_search.search(db_session, gateway, "EMI", programme_code=programme, limit=20)
    )


def test_hinglish_question_finds_the_hinglish_answer(db_session, library, gateway, programme):
    result = kb_search.search(
        db_session, gateway, "kya EMI ki suvidha hai?", programme_code=programme
    )
    assert any("Haan" in hit.content for hit in result.hits[:3])


def test_same_file_twice_is_refused(db_session, library, settings, gateway, tag):
    original = kb_service.read_original(settings, library["fees"])
    with pytest.raises(ConflictError) as error:
        kb_service.upload_document(
            db_session, original, "again.docx", gateway=gateway, settings=settings
        )
    assert f"#{library['fees'].id}" in error.value.message


def test_unusable_files_save_nothing(db_session, settings, gateway):
    before = db_session.scalar(select(func.count(KbDocument.id)))
    for content, name in ((b"x", "old.doc"), (b"%PDF-1.4 broken", "bad.pdf"), (b"", "e.txt")):
        with pytest.raises(BadRequestError):
            kb_service.upload_document(
                db_session, content, name, gateway=gateway, settings=settings
            )
    assert db_session.scalar(select(func.count(KbDocument.id))) == before


def test_unknown_programme(db_session, settings, gateway, tag):
    with pytest.raises(BadRequestError, match="does not exist"):
        kb_service.upload_document(
            db_session,
            tagged_text("nvu_pgc_hrm_overview.md", tag + "x"),
            "x.md",
            programme_code="NOPE-999",
            gateway=gateway,
            settings=settings,
        )


def test_new_version_archives_the_old_one(db_session, library, settings, gateway, programme, tag):
    new, _ = kb_service.upload_document(
        db_session,
        tagged_docx(tag + "-v2"),
        "fees_v2.docx",
        title="Fees 2027 v2",
        programme_code=programme,
        replaces_id=library["fees"].id,
        gateway=gateway,
        settings=settings,
    )
    db_session.refresh(library["fees"])
    assert library["fees"].status == "archived" and new.status == "active"
    result = kb_search.search(
        db_session, gateway, "online MBA fees and EMI", programme_code=programme
    )
    assert result.hits[0].document_id == new.id


def test_reprocess_and_delete(db_session, library, settings, gateway):
    doc = library["brochure"]
    before = kb_service.piece_counts(db_session, [doc.id])[doc.id]
    report = kb_service.reprocess(db_session, doc.id, gateway=gateway, settings=settings)
    assert report.pieces == before and doc.status == "active"
    name = kb_service.delete_document(db_session, doc.id)
    assert db_session.get(KbDocument, doc.id) is None
    assert (
        db_session.scalar(select(func.count(KbChunk.id)).where(KbChunk.document_id == doc.id)) == 0
    )
    kb_service.remove_original(settings, name)
    assert not (settings.kb_upload_path / name).exists()


def test_manual_fact(db_session, settings, gateway, programme, tag):
    doc, report = kb_service.add_manual(
        db_session,
        f"Admissions for the January 2027 intake close on 15 December 2026 ({tag}).",
        title="Deadline",
        programme_code=programme,
        gateway=gateway,
        settings=settings,
    )
    assert doc.source_type == "manual" and report.pieces == 1
    result = kb_search.search(
        db_session, gateway, "when do admissions close", programme_code=programme
    )
    assert result.hits and result.hits[0].document_id == doc.id
    again = kb_service.reprocess(db_session, doc.id, gateway=gateway, settings=settings)
    assert again.pieces == 1


def test_edit_details(db_session, library):
    doc = kb_service.update_document(
        db_session,
        library["old"].id,
        {
            "valid_until": date.today() + timedelta(days=30),
            "programme_code": None,
            "title": "Old fees (reused)",
        },
    )
    assert doc.programme_code is None and doc.title == "Old fees (reused)"


def test_reembed_after_switching_model(db_session, library, gateway):
    meaning = MeaningGateway(gateway)
    stale = kb_search.stale_pieces(db_session, "test:test-embed")
    assert stale > 0
    result = kb_service.reembed(db_session, gateway=meaning)
    assert result["pieces"] >= stale and result["embedding_model"] == "test:test-embed"
    assert kb_search.stale_pieces(db_session, "test:test-embed") == 0


def test_upload_and_search_through_the_api(api_client, auth_headers, settings, gateway, tag):
    api_client.app.state.settings = settings
    api_client.app.state.ai_gateway = gateway
    content = tagged_text("nvu_pgc_hrm_overview.md", tag + "-api")
    response = api_client.post(
        "/api/v1/knowledge/documents",
        files={"file": ("hrm.md", content, "text/markdown")},
        data={"title": "HRM via API", "language": "en"},
        headers=auth_headers("manager"),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "active" and body["pieces"] >= 3 and body["chunks"]
    search = api_client.post(
        "/api/v1/knowledge/search",
        json={"query": "HR certificate fees"},
        headers=auth_headers("counsellor"),
    )
    assert search.status_code == 200, search.text
    assert body["id"] in [hit["document_id"] for hit in search.json()["results"]]
