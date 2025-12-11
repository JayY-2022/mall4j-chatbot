import secrets
import sqlite3
import time
from contextlib import contextmanager
from typing import Any

from .config_store import DEFAULT_DB_PATH


API_KEY_SCHEMA = """
CREATE TABLE IF NOT EXISTS api_keys (
    id TEXT PRIMARY KEY,
    key_hash TEXT NOT NULL UNIQUE,
    name TEXT,
    description TEXT,
    created_at INTEGER NOT NULL,
    last_used_at INTEGER,
    is_active INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON api_keys(key_hash);
CREATE INDEX IF NOT EXISTS idx_api_keys_active ON api_keys(is_active);
"""


@contextmanager
def _connect(db_path: str = DEFAULT_DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_api_key_db(db_path: str = DEFAULT_DB_PATH) -> None:
    with _connect(db_path) as conn:
        conn.executescript(API_KEY_SCHEMA)
        conn.commit()


def generate_api_key() -> str:
    """Generate a secure random API key."""
    # Generate a 32-byte random token and encode as hex (64 characters)
    token = secrets.token_hex(32)
    # Prefix with 'sk-' for clarity
    return f"sk-{token}"


def hash_api_key(key: str) -> str:
    """Hash an API key for storage (simple hash for now, can be upgraded to bcrypt)."""
    import hashlib
    return hashlib.sha256(key.encode()).hexdigest()


def create_api_key(
    *,
    name: str | None = None,
    description: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Create a new API key and return it with metadata."""
    init_api_key_db(db_path)
    api_key = generate_api_key()
    key_hash = hash_api_key(api_key)
    key_id = secrets.token_hex(16)
    now = int(time.time() * 1000)
    
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO api_keys (id, key_hash, name, description, created_at, is_active) VALUES (?, ?, ?, ?, ?, ?)",
            (key_id, key_hash, name, description or "", now, 1),
        )
        conn.commit()
    
    return {
        "id": key_id,
        "key": api_key,  # Only returned on creation
        "name": name or "",
        "description": description or "",
        "created_at": now,
        "last_used_at": None,
        "is_active": True,
    }


def list_api_keys(*, db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    """List all API keys (without the actual key value)."""
    init_api_key_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, name, description, created_at, last_used_at, is_active FROM api_keys ORDER BY created_at DESC"
        ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["is_active"] = bool(d.get("is_active", 1))
        result.append(d)
    return result


def get_api_key_by_hash(key_hash: str, *, db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    """Get API key metadata by hash."""
    init_api_key_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE key_hash=?", (key_hash,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["is_active"] = bool(d.get("is_active", 1))
        return d


def verify_api_key(key: str, *, db_path: str = DEFAULT_DB_PATH) -> bool:
    """Verify if an API key is valid and active."""
    key_hash = hash_api_key(key)
    key_info = get_api_key_by_hash(key_hash, db_path=db_path)
    if not key_info:
        return False
    if not key_info.get("is_active", True):
        return False
    # Update last_used_at
    now = int(time.time() * 1000)
    with _connect(db_path) as conn:
        conn.execute("UPDATE api_keys SET last_used_at=? WHERE key_hash=?", (now, key_hash))
        conn.commit()
    return True


def delete_api_key(key_id: str, *, db_path: str = DEFAULT_DB_PATH) -> bool:
    """Delete (deactivate) an API key."""
    init_api_key_db(db_path)
    with _connect(db_path) as conn:
        cursor = conn.execute("UPDATE api_keys SET is_active=0 WHERE id=?", (key_id,))
        conn.commit()
        return cursor.rowcount > 0


def activate_api_key(key_id: str, *, active: bool = True, db_path: str = DEFAULT_DB_PATH) -> bool:
    """Activate or deactivate an API key."""
    init_api_key_db(db_path)
    with _connect(db_path) as conn:
        cursor = conn.execute("UPDATE api_keys SET is_active=? WHERE id=?", (1 if active else 0, key_id))
        conn.commit()
        return cursor.rowcount > 0

