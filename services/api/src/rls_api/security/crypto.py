"""Passwords (Argon2id), opaque tokens, TOTP and at-rest encryption of TOTP secrets."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

_HASHER = PasswordHasher()  # Argon2id, library defaults (RFC 9106 low-memory profile)
# A small denylist; a production deployment should check a breached-password corpus.
COMMON = {
    "password",
    "password123",
    "123456789012",
    "qwertyuiopas",
    "letmein12345",
    "welcome12345",
    "administrator",
    "changeme1234",
    "passw0rd1234",
    "iloveyou1234",
    "singapore123",
}
# Hash of a random password, used to equalise timing when the user does not exist.
_DUMMY = _HASHER.hash(secrets.token_urlsafe(16))


class PasswordPolicyError(ValueError):
    pass


def check_password_policy(password: str, username: str) -> None:
    if len(password) < 12:
        raise PasswordPolicyError("Password must be at least 12 characters.")
    if len(password) > 256:
        raise PasswordPolicyError("Password must be at most 256 characters.")
    if username and username.lower() in password.lower():
        raise PasswordPolicyError("Password must not contain the user name.")
    if password.lower() in COMMON or len(set(password)) < 5:
        raise PasswordPolicyError("Password is too common or too simple.")


def hash_password(password: str) -> str:
    return _HASHER.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    try:
        return _HASHER.verify(stored or _DUMMY, password) and stored is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored: str) -> bool:
    return _HASHER.check_needs_rehash(stored)


def new_token(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(32)}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def constant_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


class SecretBox:
    """Fernet encryption with a key derived from the server secret (HKDF-like, SHA-256)."""

    def __init__(self, secret: str) -> None:
        key = hashlib.sha256(b"rls-totp-v1|" + secret.encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(key))

    def seal(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def open(self, value: str) -> str:
        try:
            return self._fernet.decrypt(value.encode()).decode()
        except InvalidToken as exc:
            raise ValueError("cannot decrypt secret (server secret changed?)") from exc


def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, username: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="RLS Research Platform")


def verify_totp(secret: str, code: str, last_counter: int | None = None) -> int | None:
    """Return the matched time-step counter, or None. A counter <= ``last_counter`` is a replay."""
    code = code.strip().replace(" ", "")
    if not (code.isdigit() and len(code) == 6):
        return None
    totp = pyotp.TOTP(secret)
    now = int(time.time())
    for offset in (0, -1, 1):
        counter = totp.timecode(datetime.fromtimestamp(now + offset * totp.interval, UTC))
        if constant_eq(totp.generate_otp(counter), code):
            if last_counter is not None and counter <= last_counter:
                return None
            return counter
    return None
