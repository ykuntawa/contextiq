"""File storage package."""
from app.config import settings
from app.storage.local import LocalFileStorage
from app.storage.protocol import FileStorage

__all__ = ["FileStorage", "get_storage"]


def get_storage() -> FileStorage:
    """
    Return the configured FileStorage backend.

    Endpoints should depend on this factory (or the FileStorage protocol),
    never on a concrete backend — switching `storage_backend` in settings
    (e.g. to "s3" once an S3-compatible backend is added) is the only change
    needed to move storage without touching endpoint code.
    """
    if settings.storage_backend == "local":
        return LocalFileStorage(settings.storage_local_dir)

    raise ValueError(f"Unknown storage_backend: {settings.storage_backend!r}")
