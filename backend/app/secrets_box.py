"""Encrypts users' Claude API keys at rest.

Keys are encrypted with Fernet (AES-128-CBC + HMAC). The server key comes from
DOCSENSEI_SECRET_KEY; if that isn't set, one is generated once and saved in the
data directory (fine for a single server, but set the env var in production so
a lost disk doesn't mean users must re-enter keys and a leaked disk alone
doesn't reveal them).
"""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

from .config import DATA_DIR

_KEY_FILE = DATA_DIR / "secret.key"
_fernet: Fernet | None = None


def _box() -> Fernet:
    global _fernet
    if _fernet is None:
        key = os.getenv("DOCSENSEI_SECRET_KEY")
        if not key:
            if not _KEY_FILE.exists():
                _KEY_FILE.write_bytes(Fernet.generate_key())
                _KEY_FILE.chmod(0o600)
            key = _KEY_FILE.read_text().strip()
        try:
            _fernet = Fernet(key.encode())
        except ValueError:  # any passphrase works: derive a proper Fernet key from it
            _fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))
    return _fernet


def encrypt(plain: str) -> str:
    return _box().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str | None:
    try:
        return _box().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def hint(api_key: str) -> str:
    """Safe-to-show version of a key, like 'sk-ant-…a1B2'."""
    return f"{api_key[:7]}…{api_key[-4:]}" if len(api_key) > 12 else "…"
