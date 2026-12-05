"""Where knowledge-base originals are kept, so a document can be re-processed later.

    KB_STORAGE=local   files in KB_UPLOAD_DIR on this server's disk (default)
    KB_STORAGE=blob    an Azure Blob Storage container (KB_BLOB_ACCOUNT_URL, KB_BLOB_CONTAINER),
                       signed in with the app's managed identity: no storage key anywhere.
                       The identity needs the "Storage Blob Data Contributor" role on the
                       container (or the storage account).

A file is named "<sha256 checksum><extension>", so the same file always has the same name.
Every store has the same three actions: save, read (None when the file is not there) and
delete (a file that is already gone is fine).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.errors import ServiceUnavailableError

SETUP_HINT = "run scripts\\setup.ps1 (or: uv sync in the backend folder)"


class OriginalStore(Protocol):
    where: str

    def save(self, name: str, content: bytes) -> None: ...

    def read(self, name: str) -> bytes | None: ...

    def delete(self, name: str) -> None: ...


class LocalStore:
    """A folder on this server's disk."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.where = str(folder)

    def _path(self, name: str) -> Path:
        return self.folder / Path(name).name  # a name can never point outside the folder

    def save(self, name: str, content: bytes) -> None:
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".part")
        temporary.write_bytes(content)
        os.replace(temporary, path)  # readers never see a half-written file

    def read(self, name: str) -> bytes | None:
        path = self._path(name)
        return path.read_bytes() if path.is_file() else None

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)


class BlobStore:
    """An Azure Blob Storage container (any object with the ContainerClient methods used)."""

    def __init__(self, container) -> None:
        self._container = container
        self.where = getattr(container, "url", "Azure Blob Storage")

    @staticmethod
    def _unavailable(action: str, error: Exception) -> ServiceUnavailableError:
        reason = type(error).__name__
        return ServiceUnavailableError(
            f"The knowledge-base file storage could not {action} the file ({reason}). "
            "Check KB_BLOB_ACCOUNT_URL / KB_BLOB_CONTAINER and that the app's managed "
            "identity has the Storage Blob Data Contributor role."
        )

    def save(self, name: str, content: bytes) -> None:
        from azure.core.exceptions import AzureError

        try:
            self._container.upload_blob(name, content, overwrite=True)
        except AzureError as error:
            raise self._unavailable("save", error) from error

    def read(self, name: str) -> bytes | None:
        from azure.core.exceptions import AzureError, ResourceNotFoundError

        try:
            return self._container.download_blob(name).readall()
        except ResourceNotFoundError:
            return None
        except AzureError as error:
            raise self._unavailable("read", error) from error

    def delete(self, name: str) -> None:
        from azure.core.exceptions import AzureError, ResourceNotFoundError

        try:
            self._container.delete_blob(name, delete_snapshots="include")
        except ResourceNotFoundError:
            return
        except AzureError as error:
            raise self._unavailable("delete", error) from error


def original_store(settings) -> OriginalStore:
    """The store chosen by KB_STORAGE."""
    if settings.kb_storage != "blob":
        return LocalStore(settings.kb_upload_path)
    problems = settings.kb_storage_problems()
    if problems:
        raise ServiceUnavailableError(
            "The knowledge-base file storage is not set up: " + "; ".join(problems) + "."
        )
    return _blob_store(
        settings.kb_blob_account_url.strip().rstrip("/"),
        settings.kb_blob_container,
        settings.kb_blob_managed_identity_client_id.strip(),
    )


@lru_cache(maxsize=4)
def _blob_store(account_url: str, container: str, client_id: str) -> BlobStore:
    """One client per process (it keeps its connections and sign-in token)."""
    try:
        from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
        from azure.storage.blob import ContainerClient
    except ImportError:
        raise ServiceUnavailableError(
            f"The packages azure-storage-blob and azure-identity are not installed - {SETUP_HINT}"
        ) from None
    credential = (
        ManagedIdentityCredential(client_id=client_id) if client_id else DefaultAzureCredential()
    )
    return BlobStore(ContainerClient(account_url, container, credential=credential))
