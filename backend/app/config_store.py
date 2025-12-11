import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from .mem0_instructions import DEFAULT_MEM0_CUSTOM_INSTRUCTIONS


_BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = os.getenv("CONFIG_DB_PATH", str(_BASE_DIR / "backend_data" / "config.db"))




class RuntimeConfig(BaseModel):
    default_llm_model: str = Field(default="gpt-4o-mini")
    llm_api_base: Optional[str] = Field(default=None)
    llm_api_key: Optional[str] = Field(default=None)
    langfuse_host: Optional[str] = Field(default=None)
    langfuse_public_key: Optional[str] = Field(default=None)
    langfuse_secret_key: Optional[str] = Field(default=None)
    mem0_url: Optional[str] = Field(default=None)
    mem0_token: Optional[str] = Field(default=None)
    mem0_org_id: Optional[str] = Field(default=None)
    mem0_project_id: Optional[str] = Field(default=None)
    mem0_custom_instructions: Optional[str] = Field(default=DEFAULT_MEM0_CUSTOM_INSTRUCTIONS)
    mcp_servers: list[str] = Field(default_factory=list)
    commerce_mcp_url: Optional[str] = Field(default=None)
    commerce_mcp_api_key: Optional[str] = Field(default=None)
    api_base_path: str = Field(default="/api")

    class Config:
        arbitrary_types_allowed = True


SCHEMA = """
CREATE TABLE IF NOT EXISTS runtime_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    data TEXT NOT NULL
);
"""


@contextmanager
def _connect(db_path: str = DEFAULT_DB_PATH):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    with _connect(db_path) as conn:
        conn.execute(SCHEMA)
        conn.commit()


def load_config(db_path: str = DEFAULT_DB_PATH) -> RuntimeConfig:
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT data FROM runtime_config WHERE id = 1").fetchone()
        if row is None:
            cfg = RuntimeConfig()
            save_config(cfg, db_path=db_path)
            return cfg
        cfg = RuntimeConfig.model_validate_json(row["data"])
        return cfg


def save_config(cfg: RuntimeConfig, db_path: str = DEFAULT_DB_PATH) -> RuntimeConfig:
    init_db(db_path)
    data = cfg.model_dump_json()
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO runtime_config (id, data) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            (data,),
        )
        conn.commit()
    return cfg
