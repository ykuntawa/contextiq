"""Protocol definition for file storage backends."""
from typing import Protocol


class FileStorage(Protocol):
    """
    Protocol for storing uploaded files.

    Any backend (local disk, S3-compatible object storage, etc.) must implement
    this. Endpoints depend only on this Protocol, never on a concrete backend,
    so switching storage_backend in config is the only change needed to move
    from local disk to S3.
    """

    async def save(self, tenant_id: int, filename: str, content: bytes) -> str:
        """
        Persist file content and return a storage key/path that can be used
        to retrieve it later.

        Args:
            tenant_id: Tenant the file belongs to (used for scoping storage).
            filename: Original filename.
            content: Raw file bytes.

        Returns:
            A storage key/path identifying the stored file.
        """
        ...

    async def read(self, key: str) -> bytes:
        """
        Read back file content previously written by save().

        Args:
            key: The storage key/path returned by save().

        Returns:
            Raw file bytes.
        """
        ...
