"""Encrypt a user's OpenAI key before it touches the database."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class EncryptionError(RuntimeError):
    pass


def _fernet(key: str) -> Fernet:
    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise EncryptionError("APP_ENCRYPTION_KEY must be a Fernet key") from exc


def encrypt_secret(plaintext: str, key: str) -> str:
    if not plaintext.strip():
        raise EncryptionError("refusing to store an empty secret")
    return _fernet(key).encrypt(plaintext.strip().encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, key: str) -> str:
    try:
        return _fernet(key).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise EncryptionError("stored secret could not be decrypted") from exc


def hint(plaintext: str) -> str:
    tail = plaintext.strip()[-4:]
    return f"…{tail}" if tail else ""
