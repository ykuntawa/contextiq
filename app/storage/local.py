"""Local disk file storage implementation."""
import uuid
from pathlib import Path


class LocalFileStorage:
    """
    Local disk implementation of FileStorage.

    Files are written to <base_dir>/<tenant_id>/<uuid>_<filename>.
    Implements the FileStorage protocol — see protocol.py for the swap-to-S3 contract.
    """

    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)

    async def save(self, tenant_id: int, filename: str, content: bytes) -> str:
        """Write content to disk under a tenant-scoped subdirectory."""
        tenant_dir = self.base_dir / str(tenant_id)
        tenant_dir.mkdir(parents=True, exist_ok=True)

        stored_name = f"{uuid.uuid4()}_{filename}"
        file_path = tenant_dir / stored_name
        file_path.write_bytes(content)

        return str(file_path)

    async def read(self, key: str) -> bytes:
        """Read content back from disk. key is the path save() returned."""
        return Path(key).read_bytes()
