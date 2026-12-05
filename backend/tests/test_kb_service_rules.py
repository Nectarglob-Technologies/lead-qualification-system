"""Knowledge base, field rules and file storage (Step 15). No database."""

from types import SimpleNamespace

import pytest

pytest.importorskip("sqlalchemy")

from app.services import kb_service  # noqa: E402


def test_titles():
    assert kb_service.normalise_title("  NVU   fees  2027 ") == "NVU fees 2027"
    with pytest.raises(ValueError):
        kb_service.normalise_title("   ")
    with pytest.raises(ValueError):
        kb_service.normalise_title("x" * 201)
    assert kb_service.title_from_file("nvu_online-mba_fees.docx") == "nvu online mba fees"


def test_languages():
    assert kb_service.normalise_language(" HI ") == "hi"
    assert kb_service.normalise_language(None) == "en"
    with pytest.raises(ValueError):
        kb_service.normalise_language("hindi")


def test_embedded_text_has_context():
    doc = SimpleNamespace(title="NVU fees 2027")
    assert kb_service.embedding_text(doc, "EMI options", "From ₹6,700.") == (
        "NVU fees 2027\nEMI options\nFrom ₹6,700."
    )
    assert kb_service.embedding_text(doc, None, "Text") == "NVU fees 2027\nText"


def test_originals_are_kept_by_checksum(tmp_path):
    from app.core.config import Settings

    settings = Settings(_env_file=None, kb_upload_dir=str(tmp_path / "kb"))
    doc = SimpleNamespace(checksum=kb_service.checksum(b"abc"), file_name="Fees.PDF")
    kb_service._store(settings, doc, b"abc")
    name = kb_service.original_name(doc)
    assert name.endswith(".pdf") and (tmp_path / "kb" / name).read_bytes() == b"abc"
    assert kb_service.read_original(settings, doc) == b"abc"
    assert not list((tmp_path / "kb").glob("*.part"))
    kb_service.remove_original(settings, name)
    assert kb_service.read_original(settings, doc) is None
    kb_service.remove_original(settings, name)  # already gone: fine
    manual = SimpleNamespace(checksum="x", file_name=None)
    assert kb_service.original_name(manual) == "x.txt"
    assert kb_service.read_original(settings, SimpleNamespace(checksum=None, file_name="a")) is None


def test_relative_upload_dir_is_inside_the_project():
    from app.core.config import PROJECT_ROOT, Settings

    assert Settings(_env_file=None).kb_upload_path == PROJECT_ROOT / "uploads" / "kb"
