from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import aiosqlite
import httpx
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from .config_store import RuntimeConfig
from .mem0_instructions import normalize_mem0_instructions

logger = logging.getLogger(__name__)


MEMORY_DB_PATH = os.getenv("MEMORY_DB_PATH", str(Path(__file__).resolve().parent.parent / "backend_data" / "memory.sqlite"))


async def create_checkpointer(db_path: str = MEMORY_DB_PATH):
    """Create a LangGraph checkpointer backed by SQLite; fall back to in-memory saver."""
    try:
        os.makedirs(Path(db_path).parent, exist_ok=True)
        conn = await aiosqlite.connect(db_path)
        logger.info("AsyncSqliteSaver ready at %s", db_path)
        return AsyncSqliteSaver(conn)
    except Exception:  # noqa: BLE001
        logger.exception("sqlite checkpointer init failed, using in-memory saver")
        return MemorySaver()


async def close_checkpointer(checkpointer) -> None:
    conn = getattr(checkpointer, "conn", None)
    if conn is None:
        return
    try:
        await conn.close()
        logger.info("sqlite checkpointer closed")
    except Exception:  # noqa: BLE001
        logger.warning("failed to close sqlite checkpointer", exc_info=True)


async def create_mem0_client(cfg: RuntimeConfig):
    if not cfg.mem0_token:
        return None
    try:
        from mem0.client.main import AsyncMemoryClient
    except Exception:  # noqa: BLE001
        logger.exception("mem0 sdk import failed")
        return None

    try:
        # 如果 org_id 或 project_id 为空字符串，转换为 None 以使用默认值
        org_id = cfg.mem0_org_id if cfg.mem0_org_id and cfg.mem0_org_id.strip() else None
        project_id = cfg.mem0_project_id if cfg.mem0_project_id and cfg.mem0_project_id.strip() else None
        
        client = AsyncMemoryClient(
            api_key=cfg.mem0_token,
            host=cfg.mem0_url,
            org_id=org_id,
            project_id=project_id,
        )
        org_info = f" org={org_id}" if org_id else " (使用默认 org)"
        project_info = f" project={project_id}" if project_id else " (使用默认 project)"
        logger.info("mem0 client initialized host=%s%s%s", cfg.mem0_url or "default", org_info, project_info)
        return client
    except Exception:  # noqa: BLE001
        logger.exception("mem0 client init failed")
        return None


async def sync_mem0_custom_instructions(cfg: RuntimeConfig, *, client=None) -> bool:
    """Write default/custom instructions to mem0 and verify via read-back.

    Returns True on success, False on any failure. Never raises to avoid blocking chat.
    """

    client = client or await create_mem0_client(cfg)
    if client is None:
        return False

    instructions = normalize_mem0_instructions(getattr(cfg, "mem0_custom_instructions", None))
    try:
        # 检查 client 是否支持 project 属性（新版本 API）
        if not hasattr(client, "project"):
            logger.warning(
                "mem0 SDK 版本不支持 project API，跳过 custom instructions 同步。"
                "如需使用此功能，请升级 mem0ai 到支持 project API 的版本。"
            )
            return False
        
        await client.project.update(custom_instructions=instructions)
        resp = await client.project.get(fields=["custom_instructions"])
        current = None
        if isinstance(resp, dict):
            current = resp.get("custom_instructions")
        ok = (current or "").strip() == instructions.strip()
        if not ok:
            logger.warning("mem0 instructions mismatch after update (len=%s)", len(instructions))
        else:
            logger.info("mem0 custom instructions synced (len=%s)", len(instructions))
        return ok
    except AttributeError:
        logger.warning(
            "mem0 SDK 版本不支持 project API，跳过 custom instructions 同步。"
            "当前版本可能不支持更新项目配置。"
        )
        return False
    except httpx.HTTPStatusError as err:
        if err.response and err.response.status_code == 404:
            logger.warning(
                "mem0 instructions sync failed: 项目不存在 (404)。"
                "如果使用默认 org/project，请确保服务器上存在默认项目，"
                "或者在前端配置中填写正确的 mem0 组织 ID 和项目 ID。"
            )
        else:
            logger.warning("mem0 instructions sync failed: %s", err, exc_info=True)
        return False
    except Exception:  # noqa: BLE001
        logger.warning("mem0 instructions sync failed", exc_info=True)
        return False


async def load_mem0_history(
    cfg: RuntimeConfig,
    session_id: str | None,
    user_id: str,
    agent_key: str | None = None,
    query: str | None = None,
    *,
    client=None,
) -> list[Any]:
    client = client or await create_mem0_client(cfg)
    if client is None:
        return []

    search_text = (query or "").strip() or "recent conversation"
    filter_terms: list[dict[str, Any]] = [{"user_id": user_id}]
    if agent_key:
        # 仅按 user_id + agent_id 过滤；不再使用 session_id/thread_id 以避免漏召回
        filter_terms.append({"metadata": {"agent_id": agent_key}})

    filters: dict[str, Any] = {"AND": filter_terms} if len(filter_terms) > 1 else filter_terms[0]
    search_kwargs = {"filters": filters}

    try:
        result = await client.search(search_text, **search_kwargs)
        records = result.get("results", []) if isinstance(result, dict) else result or []
        messages: list[Any] = []
        for rec in records:
            text = ""
            if isinstance(rec, dict):
                text = rec.get("text") or rec.get("content") or rec.get("value") or rec.get("answer", "") or rec.get("memory")
            else:
                text = str(rec)
            text = str(text or "").strip()
            if not text:
                continue
            messages.append(text)
            if len(messages) >= 5:
                break
        logger.info("mem0 recall user=%s session=%s hits=%s", user_id, session_id, len(messages))
        if messages:
            return messages
        # fallback: retry with user_id-only filter when previous search returned empty
        try:
            result = await client.search(search_text, filters={"user_id": user_id})
            records = result.get("results", []) if isinstance(result, dict) else result or []
            messages = []
            for rec in records:
                text = ""
                if isinstance(rec, dict):
                    text = rec.get("text") or rec.get("content") or rec.get("value") or rec.get("answer", "") or rec.get("memory")
                else:
                    text = str(rec)
                text = str(text or "").strip()
                if not text:
                    continue
                messages.append(text)
                if len(messages) >= 5:
                    break
            logger.info("mem0 recall fallback(user-only) user=%s session=%s hits=%s", user_id, session_id, len(messages))
            return messages
        except Exception:
            logger.warning("mem0 recall fallback(user-only) failed user=%s session=%s", user_id, session_id, exc_info=True)
            return []
    except httpx.HTTPStatusError as err:
        detail = err.response.text if err.response is not None else str(err)
        logger.warning(
            "mem0 recall http error status=%s user=%s session=%s detail=%s",
            getattr(err.response, "status_code", None),
            user_id,
            session_id,
            detail,
        )
        # Retry once with minimal user_id-only filter
        try:
            result = await client.search(search_text, filters={"user_id": user_id})
            records = result.get("results", []) if isinstance(result, dict) else result or []
            messages: list[Any] = []
            for rec in records:
                text = ""
                if isinstance(rec, dict):
                    text = rec.get("text") or rec.get("content") or rec.get("value") or rec.get("answer", "") or rec.get("memory")
                else:
                    text = str(rec)
                text = str(text or "").strip()
                if not text:
                    continue
                messages.append(text)
                if len(messages) >= 5:
                    break
            logger.info("mem0 recall retry(user-only) user=%s session=%s hits=%s", user_id, session_id, len(messages))
            return messages
        except Exception:
            logger.warning("mem0 recall retry failed user=%s session=%s", user_id, session_id, exc_info=True)
        return []
    except Exception:  # noqa: BLE001
        logger.warning("mem0 recall failed user=%s session=%s", user_id, session_id, exc_info=True)
        return []


async def write_mem0_history(cfg: RuntimeConfig, state: dict, *, client=None) -> None:
    memory_enabled = state.get("memory_enabled")
    if not memory_enabled:
        return
    client = client or await create_mem0_client(cfg)
    if client is None:
        logger.debug(
            "mem0 write skipped (missing client) user=%s session=%s", state.get("user_id"), state.get("session_id")
        )
        return

    # Prefer explicit turn texts if provided (single turn from caller), else infer from messages.
    turn_user = state.get("turn_user_text") or ""
    turn_assistant = state.get("turn_assistant_text") or ""

    payload: list[dict[str, str]] = []
    if turn_user and turn_assistant:
        payload = [
            {"role": "user", "content": str(turn_user)},
            {"role": "assistant", "content": str(turn_assistant)},
        ]
    else:
        messages = state.get("messages", []) or []
        if not messages:
            return
        assistant_roles = {"ai", "assistant"}
        human_roles = {"human", "user"}
        last_assistant = next((m for m in reversed(messages) if getattr(m, "type", getattr(m, "role", "")) in assistant_roles), None)
        last_user = next((m for m in reversed(messages) if getattr(m, "type", getattr(m, "role", "")) in human_roles), None)
        if last_user and last_assistant:
            payload = [
                {"role": "user", "content": getattr(last_user, "content", "")},
                {"role": "assistant", "content": getattr(last_assistant, "content", "")},
            ]
        else:
            logger.info(
                "mem0 write skipped missing turn parts user=%s assistant=%s session=%s msgs=%s",
                bool(last_user),
                bool(last_assistant),
                state.get("session_id"),
                len(messages),
            )
            return

    metadata = {
        "session_id": state.get("session_id"),
        "agent_id": state.get("agent_id"),
        "trace_id": state.get("trace_id"),
        "conversation_type": state.get("conversation_type") or state.get("route"),
    }
    try:
        logger.info(
            "mem0 write start user=%s session=%s payload_roles=%s metadata_keys=%s",
            state.get("user_id"),
            metadata.get("session_id"),
            [m.get("role") for m in payload],
            list(metadata.keys()),
        )
        resp = await client.add(payload, user_id=state.get("user_id"), metadata=metadata, infer=True)
        logger.info(
            "mem0 write success user=%s session=%s resp_keys=%s",
            state.get("user_id"),
            metadata.get("session_id"),
            list(resp.keys()) if isinstance(resp, dict) else type(resp).__name__,
        )
    except Exception:  # noqa: BLE001
        logger.warning(
            "mem0 write failed user=%s session=%s payload_len=%s",
            state.get("user_id"),
            metadata.get("session_id"),
            len(payload),
            exc_info=True,
        )
