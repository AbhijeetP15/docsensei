"""SQLite for users, sessions and document records. Chunks live in ChromaDB."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import contextmanager

from .config import SQLITE_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  pw_hash TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  filename TEXT NOT NULL,
  doc_type TEXT NOT NULL,
  pages INTEGER NOT NULL,
  chunks INTEGER NOT NULL,
  created_at REAL NOT NULL
);
"""


@contextmanager
def conn():
    c = sqlite3.connect(SQLITE_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


# Columns added after v0.1; added to old databases on startup.
MIGRATIONS = {
    "users": {"api_key_enc": "TEXT", "api_key_hint": "TEXT"},
    "documents": {"ocr": "INTEGER NOT NULL DEFAULT 0"},
}


def init() -> None:
    with conn() as c:
        c.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for col, ddl in cols.items():
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def _hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"{salt.hex()}${digest.hex()}"


def _verify(password: str, stored: str) -> bool:
    salt_hex, _ = stored.split("$", 1)
    return hmac.compare_digest(_hash(password, bytes.fromhex(salt_hex)), stored)


def create_user(email: str, password: str) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO users (email, pw_hash, created_at) VALUES (?, ?, ?)",
            (email.lower().strip(), _hash(password), time.time()),
        )
        return cur.lastrowid


def check_login(email: str, password: str) -> int | None:
    with conn() as c:
        row = c.execute("SELECT id, pw_hash FROM users WHERE email = ?", (email.lower().strip(),)).fetchone()
    if row and _verify(password, row["pw_hash"]):
        return row["id"]
    return None


def new_token(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with conn() as c:
        c.execute("INSERT INTO tokens VALUES (?, ?, ?)", (token, user_id, time.time()))
    return token


def user_for_token(token: str) -> int | None:
    with conn() as c:
        row = c.execute("SELECT user_id FROM tokens WHERE token = ?", (token,)).fetchone()
    return row["user_id"] if row else None


def add_document(doc_id: str, user_id: int, filename: str, doc_type: str, pages: int, chunks: int, ocr: bool = False) -> None:
    with conn() as c:
        c.execute(
            "INSERT INTO documents (id, user_id, filename, doc_type, pages, chunks, created_at, ocr) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (doc_id, user_id, filename, doc_type, pages, chunks, time.time(), int(ocr)),
        )


def list_documents(user_id: int) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT * FROM documents WHERE user_id = ? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def delete_document(doc_id: str, user_id: int) -> bool:
    with conn() as c:
        cur = c.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
        return cur.rowcount > 0


def get_user(user_id: int) -> dict:
    with conn() as c:
        row = c.execute("SELECT id, email, api_key_enc, api_key_hint FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row)


def set_api_key(user_id: int, enc: str | None, hint: str | None) -> None:
    with conn() as c:
        c.execute("UPDATE users SET api_key_enc = ?, api_key_hint = ? WHERE id = ?", (enc, hint, user_id))


def delete_token(token: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM tokens WHERE token = ?", (token,))
