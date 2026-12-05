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
    path = kb_service.stored_path(settings, doc)
    assert path.read_bytes() == b"abc" and path.name.endswith(".pdf")
    assert not list(path.parent.glob("*.part"))
    kb_service.remove_file(path)
    assert not path.exists()
    kb_service.remove_file(path)  # already gone: fine
    manual = SimpleNamespace(checksum="x", file_name=None)
    assert kb_service.stored_path(settings, manual).name == "x.txt"


def test_relative_upload_dir_is_inside_the_project():
    from app.core.config import PROJECT_ROOT, Settings

    assert Settings(_env_file=None).kb_upload_path == PROJECT_ROOT / "uploads" / "kb"
