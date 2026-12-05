"""Knowledge-base original files: the local folder and Azure Blob Storage. No database and
no Azure account: the Blob container is a stand-in object."""

from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from app.core.config import Settings  # noqa: E402
from app.core.errors import ServiceUnavailableError  # noqa: E402
from app.services import kb_files  # noqa: E402

ACCOUNT = "https://lqastorage.blob.core.windows.net"


def make(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)


# --- local folder -------------------------------------------------------------------------
def test_local_store_saves_reads_and_deletes(tmp_path):
    store = kb_files.original_store(make(kb_upload_dir=str(tmp_path / "kb")))
    assert isinstance(store, kb_files.LocalStore)
    assert store.read("abc.pdf") is None
    store.save("abc.pdf", b"one")
    store.save("abc.pdf", b"two")  # saving again replaces it
    assert store.read("abc.pdf") == b"two"
    assert not list((tmp_path / "kb").glob("*.part"))
    store.delete("abc.pdf")
    store.delete("abc.pdf")  # already gone: fine
    assert store.read("abc.pdf") is None


def test_local_store_never_writes_outside_its_folder(tmp_path):
    store = kb_files.LocalStore(tmp_path / "kb")
    store.save("../escape.txt", b"x")
    assert (tmp_path / "kb" / "escape.txt").is_file()
    assert not (tmp_path / "escape.txt").exists()


# --- settings ------------------------------------------------------------------------------
def test_local_storage_needs_no_blob_settings():
    assert make().kb_storage == "local"
    assert make().kb_storage_problems() == []


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, "KB_BLOB_ACCOUNT_URL is not set"),
        ({"kb_blob_account_url": "http://x.blob.core.windows.net"}, "must start with https://"),
        ({"kb_blob_account_url": ACCOUNT, "kb_blob_container": "KB_Files"}, "KB_BLOB_CONTAINER"),
        ({"kb_blob_account_url": ACCOUNT, "kb_blob_container": "ab"}, "KB_BLOB_CONTAINER"),
        ({"kb_blob_account_url": ACCOUNT, "kb_blob_container": "kb--x"}, "KB_BLOB_CONTAINER"),
    ],
)
def test_blob_settings_are_checked(overrides, expected):
    problems = make(kb_storage="blob", **overrides).kb_storage_problems()
    assert any(expected in p for p in problems), problems


def test_good_blob_settings():
    s = make(kb_storage="blob", kb_blob_account_url=ACCOUNT, kb_blob_container="kb-originals")
    assert s.kb_storage_problems() == []


def test_blob_store_is_refused_when_not_set_up():
    with pytest.raises(ServiceUnavailableError, match="KB_BLOB_ACCOUNT_URL"):
        kb_files.original_store(make(kb_storage="blob"))


# --- Azure Blob Storage (stand-in container) -----------------------------------------------
class FakeDownload:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def readall(self) -> bytes:
        return self.data


class FakeContainer:
    url = f"{ACCOUNT}/kb-originals"

    def __init__(self, fail_with: Exception | None = None) -> None:
        self.blobs: dict[str, bytes] = {}
        self.fail_with = fail_with

    def _check(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with

    def upload_blob(self, name, data, overwrite=False):
        self._check()
        assert overwrite is True
        self.blobs[name] = data

    def download_blob(self, name):
        from azure.core.exceptions import ResourceNotFoundError

        self._check()
        if name not in self.blobs:
            raise ResourceNotFoundError("The specified blob does not exist.")
        return FakeDownload(self.blobs[name])

    def delete_blob(self, name, delete_snapshots=None):
        from azure.core.exceptions import ResourceNotFoundError

        self._check()
        assert delete_snapshots == "include"
        if self.blobs.pop(name, None) is None:
            raise ResourceNotFoundError("The specified blob does not exist.")


def test_blob_store_saves_reads_and_deletes():
    pytest.importorskip("azure.core")
    container = FakeContainer()
    store = kb_files.BlobStore(container)
    assert store.where == f"{ACCOUNT}/kb-originals"
    assert store.read("abc.pdf") is None
    store.save("abc.pdf", b"content")
    assert container.blobs == {"abc.pdf": b"content"}
    assert store.read("abc.pdf") == b"content"
    store.delete("abc.pdf")
    store.delete("abc.pdf")  # already gone: fine
    assert container.blobs == {}


@pytest.mark.parametrize("action", ["save", "read", "delete"])
def test_blob_store_errors_become_a_clear_message(action):
    pytest.importorskip("azure.core")
    from azure.core.exceptions import ClientAuthenticationError

    store = kb_files.BlobStore(FakeContainer(fail_with=ClientAuthenticationError("no token")))
    call = {"save": lambda: store.save("a.pdf", b"x"), "read": lambda: store.read("a.pdf")}
    call["delete"] = lambda: store.delete("a.pdf")
    with pytest.raises(ServiceUnavailableError, match="Storage Blob Data Contributor") as error:
        call[action]()
    assert "no token" not in error.value.message  # Azure's own text is not shown to users


def test_blob_store_signs_in_with_the_managed_identity():
    pytest.importorskip("azure.storage.blob")
    from azure.identity import DefaultAzureCredential, ManagedIdentityCredential

    kb_files._blob_store.cache_clear()
    try:
        with_id = make(
            kb_storage="blob",
            kb_blob_account_url=ACCOUNT + "/",
            kb_blob_managed_identity_client_id="11111111-2222-3333-4444-555555555555",
        )
        store = kb_files.original_store(with_id)
        assert isinstance(store, kb_files.BlobStore)
        assert store.where == f"{ACCOUNT}/kb-originals"
        assert isinstance(store._container.credential, ManagedIdentityCredential)
        assert kb_files.original_store(with_id) is store  # one client per process

        default = make(kb_storage="blob", kb_blob_account_url=ACCOUNT)
        store = kb_files.original_store(default)
        assert isinstance(store._container.credential, DefaultAzureCredential)
    finally:
        kb_files._blob_store.cache_clear()
