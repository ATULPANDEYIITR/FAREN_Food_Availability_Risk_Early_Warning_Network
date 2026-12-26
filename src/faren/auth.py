"""Password and opaque-session token primitives for FAREN authentication."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets


_SCRYPT_N = 1 << 14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_LENGTH = 64


def hash_password(password: str) -> str:
    """Hash a password with a unique salt using the standard-library scrypt KDF."""
    if len(password) < 12 or len(password) > 128:
        raise ValueError("Password must contain between 12 and 128 characters")
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R,
        p=_SCRYPT_P, dklen=_SCRYPT_LENGTH, maxmem=64 * 1024 * 1024,
    )
    encode = lambda value: base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")
    return "scrypt$" + str(_SCRYPT_N) + "$" + str(_SCRYPT_R) + "$" + str(_SCRYPT_P) + "$" + encode(salt) + "$" + encode(derived)


def verify_password(password: str, encoded: str) -> bool:
    """Verify a stored scrypt password hash without exposing comparison timing."""
    try:
        algorithm, n, r, p, salt_text, digest_text = encoded.split("$", 5)
        if algorithm != "scrypt":
            return False
        decode = lambda value: base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        salt, expected = decode(salt_text), decode(digest_text)
        if (
            int(n) != _SCRYPT_N
            or int(r) != _SCRYPT_R
            or int(p) != _SCRYPT_P
            or len(salt) != 16
            or len(expected) != _SCRYPT_LENGTH
        ):
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P,
            dklen=_SCRYPT_LENGTH, maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, UnicodeError):
        return False


def new_token() -> str:
    """Create an opaque, cryptographically random bearer token."""
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    """Return the one-way digest stored for a session or CSRF token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
