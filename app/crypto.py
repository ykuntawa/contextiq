"""Encryption at rest for tenant-supplied secrets (e.g. BYOK LLM API keys)."""
from cryptography.fernet import Fernet

from app.config import settings

_fernet = Fernet(settings.encryption_key.encode())


def encrypt(plaintext: str) -> str:
    """Encrypt a secret for storage. Returns a string safe to persist in a DB column."""
    return _fernet.encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str:
    """Decrypt a secret previously encrypted with encrypt()."""
    return _fernet.decrypt(ciphertext.encode()).decode()
