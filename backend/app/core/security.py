from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from uuid import UUID

import jwt
from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash

_PASSWORD_HASHER = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = _PASSWORD_HASHER.hash("not-a-real-user-password")
_JWT_ALGORITHM = "HS256"


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = os.getenv("PII_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("PII_ENCRYPTION_KEY must be configured")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("PII_ENCRYPTION_KEY is not a valid Fernet key") from exc


def encrypt_bytes(value: bytes) -> bytes:
    return _fernet().encrypt(value)


def decrypt_bytes(value: bytes) -> bytes:
    try:
        return _fernet().decrypt(value)
    except InvalidToken as exc:
        raise RuntimeError("Encrypted data could not be decrypted") from exc


def encrypt_text(value: str) -> bytes:
    return encrypt_bytes(value.encode("utf-8"))


def decrypt_text(value: bytes) -> str:
    return decrypt_bytes(value).decode("utf-8")


def hash_email(email: str) -> str:
    key = os.getenv("EMAIL_LOOKUP_SECRET")
    if not key or len(key) < 32:
        raise RuntimeError("EMAIL_LOOKUP_SECRET must contain at least 32 characters")
    normalized_email = email.strip().casefold()
    return hmac.new(
        key.encode("utf-8"),
        normalized_email.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def hash_password(password: str) -> str:
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    is_valid = _PASSWORD_HASHER.verify(
        password,
        password_hash or _DUMMY_PASSWORD_HASH,
    )
    return password_hash is not None and is_valid


def create_access_token(user_id: UUID, *, expires_minutes: int = 30) -> str:
    secret = os.getenv("JWT_SECRET")
    if not secret or len(secret) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 characters")
    if expires_minutes < 1:
        raise ValueError("expires_minutes must be positive")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=expires_minutes),
    }
    return jwt.encode(payload, secret, algorithm=_JWT_ALGORITHM)


def decode_access_token(token: str) -> UUID:
    secret = os.getenv("JWT_SECRET")
    if not secret or len(secret) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 characters")
    payload = jwt.decode(token, secret, algorithms=[_JWT_ALGORITHM])
    subject = payload.get("sub")
    if not isinstance(subject, str):
        raise jwt.InvalidTokenError("Token subject is missing")
    try:
        return UUID(subject)
    except ValueError as exc:
        raise jwt.InvalidTokenError("Token subject is invalid") from exc
