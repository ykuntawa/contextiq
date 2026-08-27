"""Tests for the secret-at-rest encryption helper."""
from app.crypto import decrypt, encrypt


def test_encrypt_decrypt_roundtrip():
    plaintext = "sk-ant-fake-test-key-12345"

    ciphertext = encrypt(plaintext)

    assert ciphertext != plaintext
    assert decrypt(ciphertext) == plaintext
