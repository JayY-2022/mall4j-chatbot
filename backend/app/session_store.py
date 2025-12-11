import sqlite3
import time
import uuid
from contextlib import contextmanager
from typing import Any

from .config_store import DEFAULT_DB_PATH


SESSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    agent_key TEXT,
    title TEXT,
    memory_enabled INTEGER DEFAULT 0,
    summary TEXT,
    deleted INTEGER DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user_updated ON sessions(user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_agent ON sessions(agent_key);
"""

MESSAGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    user_id TEXT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_messages_session_created ON messages(session_id, created_at DESC);
"""


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Ensure new columns exist for existing databases."""
    cur = conn.execute("PRAGMA table_info(sessions)")
    cols = {row[1] for row in cur.fetchall()}
    to_add = []
    if "summary" not in cols:
        to_add.append("ALTER TABLE sessions ADD COLUMN summary TEXT")
    if "deleted" not in cols:
        to_add.append("ALTER TABLE sessions ADD COLUMN deleted INTEGER DEFAULT 0")
    if "memory_enabled" not in cols:
        to_add.append("ALTER TABLE sessions ADD COLUMN memory_enabled INTEGER DEFAULT 0")
    for stmt in to_add:
        try:
            conn.execute(stmt)
        except Exception:
            pass
    try:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_deleted ON sessions(deleted)")
    except Exception:
        pass


@contextmanager
def _connect(db_path: str = DEFAULT_DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_session_db(db_path: str = DEFAULT_DB_PATH) -> None:
    with _connect(db_path) as conn:
        conn.executescript(SESSION_SCHEMA)
        conn.executescript(MESSAGE_SCHEMA)
        _ensure_columns(conn)
        conn.commit()


def create_session(
    *, user_id: str, memory_enabled: bool = False, title: str | None = None, agent_key: str | None = None, db_path: str = DEFAULT_DB_PATH
) -> dict[str, Any]:
    init_session_db(db_path)
    now = int(time.time() * 1000)
    session_id = str(uuid.uuid4())
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO sessions (id, user_id, agent_key, title, memory_enabled, summary, deleted, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                user_id,
                agent_key,
                title,
                1 if memory_enabled else 0,
                None,
                0,
                now,
                now,
            ),
        )
        conn.commit()
    return {
        "id": session_id,
        "user_id": user_id,
        "agent_key": agent_key,
        "title": title,
        "memory_enabled": bool(memory_enabled),
        "summary": None,
        "deleted": 0,
        "created_at": now,
        "updated_at": now,
    }


def get_session(session_id: str, *, db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    init_session_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["memory_enabled"] = bool(d.get("memory_enabled", 0))
        return d


def list_sessions(user_id: str, *, agent_key: str | None = None, limit: int = 50, db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    init_session_db(db_path)
    with _connect(db_path) as conn:
        if agent_key:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE user_id=? AND agent_key=? AND deleted=0 ORDER BY updated_at DESC LIMIT ?",
                (user_id, agent_key, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE user_id=? AND deleted=0 ORDER BY updated_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["memory_enabled"] = bool(d.get("memory_enabled", 0))
        result.append(d)
    return result


def list_messages(
    session_id: str,
    *,
    user_id: str,
    agent_key: str | None = None,
    limit: int = 50,
    before: int | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_session_db(db_path)
    session = get_session(session_id, db_path=db_path)
    if not session:
        return []
    if session["deleted"]:
        return []
    if session["user_id"] != user_id:
        return []
    if agent_key and session.get("agent_key") not in (None, agent_key):
        return []

    with _connect(db_path) as conn:
        params: list[Any] = [session_id]
        sql = "SELECT * FROM messages WHERE session_id=?"
        if before:
            sql += " AND created_at<?"
            params.append(before)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def add_message(
    *,
    session_id: str,
    user_id: str | None,
    role: str,
    content: str,
    db_path: str = DEFAULT_DB_PATH,
) -> None:
    init_session_db(db_path)
    now = int(time.time() * 1000)
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO messages (session_id, user_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, role, content, now),
        )
        conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id))
        conn.commit()


def touch_session(session_id: str, *, db_path: str = DEFAULT_DB_PATH) -> None:
    init_session_db(db_path)
    now = int(time.time() * 1000)
    with _connect(db_path) as conn:
        conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id))
        conn.commit()


def ensure_session_owner(session_id: str, *, user_id: str, agent_key: str | None = None, db_path: str = DEFAULT_DB_PATH) -> bool:
    session = get_session(session_id, db_path=db_path)
    if not session:
        return False
    if session.get("deleted"):
        return False
    if session["user_id"] != user_id:
        return False
    if agent_key and session.get("agent_key") not in (None, agent_key):
        return False
    return True


def update_session_memory(
    session_id: str,
    *,
    user_id: str,
    agent_key: str | None = None,
    memory_enabled: bool,
    db_path: str = DEFAULT_DB_PATH,
) -> bool:
    """Toggle memory flag for an existing session if ownership matches."""
    if not ensure_session_owner(session_id, user_id=user_id, agent_key=agent_key, db_path=db_path):
        return False
    init_session_db(db_path)
    now = int(time.time() * 1000)
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE sessions SET memory_enabled=?, updated_at=? WHERE id=?",
            (1 if memory_enabled else 0, now, session_id),
        )
        conn.commit()
    return True


def delete_session(
    session_id: str,
    *,
    user_id: str,
    agent_key: str | None = None,
    hard_delete_messages: bool = True,
    db_path: str = DEFAULT_DB_PATH,
) -> bool:
    if not ensure_session_owner(session_id, user_id=user_id, agent_key=agent_key, db_path=db_path):
        return False
    with _connect(db_path) as conn:
        if hard_delete_messages:
            conn.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
        conn.execute("UPDATE sessions SET deleted=1, updated_at=? WHERE id=?", (int(time.time() * 1000), session_id))
        conn.commit()
    return True


def get_recent_messages(
    session_id: str,
    *,
    user_id: str,
    agent_key: str | None = None,
    limit: int = 10,
    db_path: str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Return recent messages in ascending order (oldest first)."""
    init_session_db(db_path)
    session = get_session(session_id, db_path=db_path)
    if not session or session.get("deleted") or session["user_id"] != user_id:
        return []
    if agent_key and session.get("agent_key") not in (None, agent_key):
        return []

    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT role, content, created_at FROM messages WHERE session_id=? ORDER BY created_at DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
    msgs = [dict(r) for r in rows]
    msgs.reverse()
    return msgs


def count_messages(session_id: str, *, db_path: str = DEFAULT_DB_PATH) -> int:
    init_session_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM messages WHERE session_id=?", (session_id,)).fetchone()
    return int(row[0]) if row else 0


def update_session_summary(
    session_id: str,
    *,
    user_id: str,
    agent_key: str | None = None,
    max_len: int = 120,
    db_path: str = DEFAULT_DB_PATH,
) -> None:
    """Generate a summary; prefer the first user message, fallback to recent context."""
    msgs = get_recent_messages(session_id, user_id=user_id, agent_key=agent_key, limit=20, db_path=db_path)
    if not msgs:
        return
    # Prefer first user message as summary
    first_user = next((m for m in msgs if m.get("role") == "user"), None)
    if first_user and first_user.get("content"):
        summary = first_user["content"].replace("\n", " ").strip()
    else:
        parts = []
        for m in msgs[-5:]:
            prefix = "U:" if m.get("role") == "user" else "A:" if m.get("role") == "assistant" else "S:"
            parts.append(f"{prefix}{m.get('content','')}")
        summary = " | ".join(parts)
        summary = summary.replace("\n", " ").strip()

    if len(summary) > max_len:
        summary = summary[:max_len].rstrip() + "…"

    with _connect(db_path) as conn:
        conn.execute("UPDATE sessions SET summary=?, updated_at=? WHERE id=?", (summary, int(time.time() * 1000), session_id))
        conn.commit()
