from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import stat
import uuid

from fastapi import UploadFile

from app.core.config import settings


class UnsafeUploadPath(ValueError):
    pass


def _verify_storage_entry(path: Path, *, directory: bool) -> None:
    entry = path.lstat()
    linked = stat.S_ISLNK(entry.st_mode) or (
        getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
    expected = stat.S_ISDIR(entry.st_mode) if directory else stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1
    if linked or not expected:
        raise UnsafeUploadPath("Unexpected storage entry. Manual review required.")


def _owned_upload_path(user_id: uuid.UUID, collection_id: uuid.UUID, file_path: str) -> tuple[Path, Path]:
    root = Path(os.path.abspath(settings.UPLOAD_DIR))
    directory = root / str(user_id) / str(collection_id)
    candidate = Path(os.path.abspath(file_path))
    if (candidate.parent != directory or ".." in Path(file_path).parts
            or ":" in candidate.name or candidate.name.endswith((".", " "))):
        raise UnsafeUploadPath("Stored PDF path is outside its collection directory.")
    return root, candidate


def _open_without_links(root: Path, candidate: Path) -> int:
    # Anchor each lookup to an open parent. O_NONBLOCK lets fstat reject a FIFO
    # without blocking on open if the entry was replaced externally.
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as directories:
        parent = os.open(root, directory_flags)
        directories.callback(os.close, parent)
        for component in candidate.relative_to(root).parts[:-1]:
            parent = os.open(component, directory_flags, dir_fd=parent)
            directories.callback(os.close, parent)
        return os.open(candidate.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)


def _open_windows_upload(root: Path, candidate: Path) -> int:
    import ctypes
    from ctypes import wintypes
    import msvcrt

    parents = (root, candidate.parent.parent, candidate.parent)
    for parent in parents:
        _verify_storage_entry(parent, directory=True)
    # Expand trusted root aliases before comparing to the actual open handle.
    expected = root.parent.resolve(strict=True) / root.name / candidate.relative_to(root)
    _verify_storage_entry(candidate, directory=False)
    fd = os.open(candidate, os.O_RDONLY | os.O_BINARY)
    try:
        final_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
        final_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
        final_path.restype = wintypes.DWORD
        buffer = ctypes.create_unicode_buffer(32768)
        length = final_path(msvcrt.get_osfhandle(fd), buffer, len(buffer), 0)
        if not 0 < length < len(buffer):
            raise UnsafeUploadPath("Could not verify the opened PDF path.")
        actual = buffer.value.removeprefix("\\\\?\\")
        if actual.startswith("UNC\\"):
            actual = "\\\\" + actual[4:]
        if Path(actual) != expected:
            raise UnsafeUploadPath("Opened PDF is outside its collection directory.")
        for parent in parents:
            _verify_storage_entry(parent, directory=True)
        _verify_storage_entry(candidate, directory=False)
        if not os.path.samestat(candidate.stat(), os.fstat(fd)):
            raise UnsafeUploadPath("Stored PDF changed during open.")
        return fd
    except BaseException:
        os.close(fd)
        raise


class StorageService:
    """
    Every file operation in the app goes through this class — never touch
    the filesystem directly from routes or other services.

    Today: saves to local disk under UPLOAD_DIR/{user_id}/{collection_id}/.
    Later: swap the internals for boto3/S3 calls. Callers never change.
    """

    def _dir_for(self, user_id: str, collection_id: str) -> str:
        path = os.path.join(settings.UPLOAD_DIR, str(user_id), str(collection_id))
        os.makedirs(path, exist_ok=True)
        return path

    def save_file(self, user_id: str, collection_id: str, file: UploadFile) -> str:
        """Saves the uploaded file, returns the path it was stored at."""
        directory = self._dir_for(user_id, collection_id)
        # Prefix with a uuid to avoid filename collisions between uploads
        safe_name = f"{uuid.uuid4()}_{file.filename}"
        full_path = os.path.join(directory, safe_name)

        with open(full_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        return full_path

    def get_file(self, file_path: str) -> bytes:
        """Reads and returns the raw bytes of a stored file."""
        with open(file_path, "rb") as f:
            return f.read()

    def open_document_pdf(self, user_id: uuid.UUID, collection_id: uuid.UUID, file_path: str):
        """Return a verified open handle and length. The caller owns the handle."""
        root, candidate = _owned_upload_path(user_id, collection_id, file_path)
        fd = _open_windows_upload(root, candidate) if os.name == "nt" else _open_without_links(root, candidate)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise UnsafeUploadPath("The opened PDF is not a regular upload.")
            return os.fdopen(fd, "rb"), info.st_size
        except BaseException:
            os.close(fd)
            raise

    def delete_file(self, file_path: str) -> None:
        """Removes a stored file. Safe to call even if it's already gone."""
        if os.path.exists(file_path):
            os.remove(file_path)

    def delete_document_pdf(
        self, user_id: uuid.UUID, collection_id: uuid.UUID, file_path: str, other_paths: list[str],
    ) -> None:
        root, candidate = _owned_upload_path(user_id, collection_id, file_path)
        directory = candidate.parent
        if any(Path(os.path.abspath(other)) == candidate for other in other_paths):
            raise UnsafeUploadPath("Stored PDF is referenced by another document.")
        try:
            for parent in (root, directory.parent, directory):
                _verify_storage_entry(parent, directory=True)
            _verify_storage_entry(candidate, directory=False)
            candidate.unlink()
        except FileNotFoundError:
            return

    def remove_empty_collection_dir(self, user_id: uuid.UUID, collection_id: uuid.UUID) -> None:
        root = Path(os.path.abspath(settings.UPLOAD_DIR))
        directory = root / str(user_id) / str(collection_id)
        try:
            for parent in (root, directory.parent, directory):
                _verify_storage_entry(parent, directory=True)
            directory.rmdir()
        except FileNotFoundError:
            return


storage_service = StorageService()
