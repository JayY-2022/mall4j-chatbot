import asyncio
import json
import logging
import os
import uuid
import time
from typing import AsyncGenerator, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Header, status, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse
from sse_starlette.event import ServerSentEvent
from openai import AsyncOpenAI
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from .config_store import DEFAULT_DB_PATH, RuntimeConfig, load_config, save_config
from .api_key_store import verify_api_key, create_api_key, list_api_keys, delete_api_key, activate_api_key
from .graph import (
    build_graph_memory,
    build_graph_stateless,
    make_memory_recall,
    make_memory_write,
    run_once_memory,
    run_once_stateless,
    run_once_memory_stream,
    run_once_stateless_stream,
)
from .memory import (
    close_checkpointer as close_memory_checkpointer,
    create_checkpointer,
    create_mem0_client,
    load_mem0_history,
    sync_mem0_custom_instructions,
    write_mem0_history,
)
from .mem0_instructions import DEFAULT_MEM0_CUSTOM_INSTRUCTIONS, normalize_mem0_instructions
from .mcp_client import discover_mcp_tools, load_mcp_tool_objects
from .session_store import (
    add_message,
    create_session,
    ensure_session_owner,
    get_session,
    get_recent_messages,
    list_messages,
    list_sessions,
    touch_session,
    update_session_summary,
    update_session_memory,
    delete_session,
)

app = FastAPI(title="Ecommerce Agent Backend", debug=True)

# 固定 API Key，优先使用环境变量，否则使用默认值（向后兼容）
EXTERNAL_API_KEY = os.getenv("EXTERNAL_API_KEY", "mall4j-chatbot-7973131e349a4b62876a7b5f33daee67")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)


DEFAULT_AGENT_ID = "default-agent"
# Debug-only default user for MCP-backed tools; external callers should override.
DEFAULT_DEBUG_USER_ID = "0fe1676cfd0c4f8ca31387d007a010b4"


def _conversation_type_from_route(route: str | None) -> str | None:
    if route == "order":
        return "support"
    if route == "product":
        return "sales"
    if route == "clarify":
        return "guide"
    return None


def _dump(obj: Any) -> str:
    """JSON dump with utf-8 output (no \\u escapes)."""
    return json.dumps(obj, ensure_ascii=False)


def get_runtime_config() -> RuntimeConfig:
    cfg = getattr(app.state, "runtime_config", None)
    if cfg is None:
        cfg = load_config()
        app.state.runtime_config = cfg
    return cfg


async def get_checkpointer():
    checkpointer = getattr(app.state, "checkpointer", None)
    if checkpointer is not None:
        return checkpointer
    checkpointer = await create_checkpointer()
    app.state.checkpointer = checkpointer
    return checkpointer


async def close_checkpointer() -> None:
    checkpointer = getattr(app.state, "checkpointer", None)
    await close_memory_checkpointer(checkpointer)


async def get_mem0_client(cfg: RuntimeConfig):
    if not cfg.mem0_token:
        return None
    client = getattr(app.state, "mem0_client", None)
    if client is not None:
        return client
    client = await create_mem0_client(cfg)
    if client:
        app.state.mem0_client = client
    return client


def build_langfuse_handler(cfg: RuntimeConfig):
    if not (cfg.langfuse_public_key and cfg.langfuse_secret_key and cfg.langfuse_host):
        logger.info("langfuse config incomplete, tracing disabled")
        return None
    try:
        from langfuse import Langfuse
        from langfuse._client.resource_manager import LangfuseResourceManager
        from langfuse.langchain import CallbackHandler
    except Exception:  # noqa: BLE001
        logger.exception("langfuse CallbackHandler import failed")
        return None

    try:
        # Reset cached clients so host/key changes take effect in a long-running process
        LangfuseResourceManager.reset()
        # Normalize host to avoid accidental double slashes when building OTLP endpoint
        host = cfg.langfuse_host.rstrip("/") if cfg.langfuse_host else None
        # Initialize client explicitly so CallbackHandler can reuse the configured project
        Langfuse(
            public_key=cfg.langfuse_public_key,
            secret_key=cfg.langfuse_secret_key,
            base_url=host,
            timeout=30,
        )
        handler = CallbackHandler(public_key=cfg.langfuse_public_key)
        logger.info("langfuse handler created for host=%s", cfg.langfuse_host)
        return handler
    except Exception:  # noqa: BLE001
        logger.exception("langfuse handler init failed")
        return None


def _build_graphs(cfg: RuntimeConfig, product_tools: list[Any], order_tools: list[Any], checkpointer=None):
    tracer = build_langfuse_handler(cfg)
    llm = build_llm(cfg, tracer)

    recall_node = make_memory_recall(
        load_short=lambda session_id, user_id, agent_key: _load_short_term_history(session_id, user_id, agent_key, HISTORY_LIMIT),
        load_long=lambda session_id, user_id, agent_key, query: _load_mem0_history(cfg, session_id, user_id, agent_key, query),
        short_limit=HISTORY_LIMIT,
    )
    write_node = make_memory_write(write_long=lambda state: _write_mem0_history(cfg, state))

    graph_memory = build_graph_memory(
        llm,
        product_tools=product_tools,
        order_tools=order_tools,
        memory_recall=recall_node,
        memory_write=write_node,
        checkpointer=checkpointer,
    )
    graph_none = build_graph_stateless(
        llm,
        product_tools=product_tools,
        order_tools=order_tools,
    )
    if tracer:
        graph_memory = graph_memory.with_config({"callbacks": [tracer]})
        graph_none = graph_none.with_config({"callbacks": [tracer]})

    app.state.graph_memory = graph_memory
    app.state.graph_none = graph_none
    app.state.langfuse = tracer
    logger.info("graphs built, tracer attached=%s", bool(tracer))


def get_graph_memory():
    graph = getattr(app.state, "graph_memory", None)
    if graph is None:
        cfg = get_runtime_config()
        product_tools = getattr(app.state, "product_tools", [])
        order_tools = getattr(app.state, "order_tools", [])
        checkpointer = getattr(app.state, "checkpointer", None)
        if checkpointer is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Checkpointer 未初始化，请重启应用"
            )
        try:
            _build_graphs(cfg, product_tools, order_tools, checkpointer)
            graph = getattr(app.state, "graph_memory", None)
        except ValueError as e:
            if "请配置 LLM" in str(e):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请配置 LLM")
            raise
    if graph is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="图未初始化，请配置 LLM")
    return graph


def get_graph_stateless():
    graph = getattr(app.state, "graph_none", None)
    if graph is None:
        cfg = get_runtime_config()
        product_tools = getattr(app.state, "product_tools", [])
        order_tools = getattr(app.state, "order_tools", [])
        checkpointer = getattr(app.state, "checkpointer", None)
        try:
            _build_graphs(cfg, product_tools, order_tools, checkpointer)
            graph = getattr(app.state, "graph_none", None)
        except ValueError as e:
            if "请配置 LLM" in str(e):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请配置 LLM")
            raise
    if graph is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="图未初始化，请配置 LLM")
    return graph


def get_tracer():
    return getattr(app.state, "langfuse", None)


def build_llm(cfg: RuntimeConfig, tracer=None):
    from langchain_openai import ChatOpenAI

    if not cfg.llm_api_key:
        raise ValueError("请配置 LLM")

    callbacks = [tracer] if tracer else None
    return ChatOpenAI(
        api_key=cfg.llm_api_key,
        base_url=cfg.llm_api_base or "https://api.openai.com/v1",
        model=cfg.default_llm_model or "gpt-4o-mini",
        temperature=0.3,
        callbacks=callbacks,
    )


def require_external_auth(api_key: str | None = EXTERNAL_API_KEY) -> None:
    if not api_key:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="未配置外部 API 密钥")


def external_auth(
    x_api_key: str | None = Header(default=None, alias="X-API-Key", convert_underscores=False),
    authorization: str | None = Header(default=None),
) -> str:
    # 支持 X-API-Key 和 Authorization: Bearer <key> 两种方式
    provided = x_api_key or (authorization.split(" ", 1)[1] if authorization and " " in authorization else authorization)
    
    if not provided:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="缺少 API 密钥")
    
    # 首先检查数据库中的 API keys
    if verify_api_key(provided):
        return provided
    
    # 向后兼容：检查固定的环境变量 API key
    if provided == EXTERNAL_API_KEY:
        return provided
    
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API 密钥无效")


class ConfigPayload(BaseModel):
    default_llm_model: str = Field(default="gpt-4o-mini")
    llm_api_base: str | None = Field(default=None)
    llm_api_key: str | None = Field(default=None)
    langfuse_host: str | None = Field(default=None)
    langfuse_public_key: str | None = Field(default=None)
    langfuse_secret_key: str | None = Field(default=None)
    mem0_url: str | None = Field(default=None)
    mem0_token: str | None = Field(default=None)
    mem0_org_id: str | None = Field(default=None)
    mem0_project_id: str | None = Field(default=None)
    mem0_custom_instructions: str | None = Field(default=DEFAULT_MEM0_CUSTOM_INSTRUCTIONS)
    mcp_servers: list[str] = Field(default_factory=list)
    commerce_mcp_url: str | None = Field(default=None)
    commerce_mcp_api_key: str | None = Field(default=None)
    api_base_path: str = Field(default="/api")


class ChatRequest(BaseModel):
    user_id: str = Field(default=DEFAULT_DEBUG_USER_ID)
    session_id: str | None = None
    message: str
    memory_enabled: bool = Field(default=False)
    trace_id: str | None = Field(default=None)
    runtime_config: dict[str, Any] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    content: str
    session_id: str | None = None
    route: str | None = None


class SessionCreateRequest(BaseModel):
    user_id: str
    title: str | None = None
    memory_enabled: bool = Field(default=False)


class Session(BaseModel):
    id: str
    user_id: str
    title: str | None = None
    memory_enabled: bool = False
    summary: str | None = None
    deleted: int | None = None
    created_at: int
    updated_at: int


class MessageRecord(BaseModel):
    role: str
    content: str
    created_at: int


class ApiKeyCreateRequest(BaseModel):
    name: str | None = Field(default=None)
    description: str | None = Field(default=None)


class ApiKeyResponse(BaseModel):
    id: str
    key: str | None = Field(default=None)  # Only returned on creation
    name: str | None = None
    description: str | None = None
    created_at: int
    last_used_at: int | None = None
    is_active: bool


HISTORY_LIMIT = 10


def _ensure_session(req: ChatRequest, *, agent_key: str | None = None) -> tuple[str, bool]:
    """Resolve or create a session; returns (session_id, memory_enabled).
    
    For external calls (agent_key is not None), if the provided session_id doesn't exist
    or doesn't belong to the user, automatically create a new session instead of raising 404.
    """
    memory_enabled = bool(getattr(req, "memory_enabled", False))
    is_external = agent_key is not None

    if req.session_id:
        if not ensure_session_owner(req.session_id, user_id=req.user_id, agent_key=agent_key):
            # For external calls, create a new session if the provided one doesn't exist or is invalid
            if is_external:
                logger.info(
                    "External call: session_id=%s doesn't exist or invalid for user=%s agent=%s, creating new session",
                    req.session_id,
                    req.user_id,
                    agent_key,
                )
                session = create_session(user_id=req.user_id, memory_enabled=memory_enabled, agent_key=agent_key)
                return session["id"], bool(session.get("memory_enabled", False))
            else:
                # For internal calls, raise 404 as before
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在或无权限")
        session = get_session(req.session_id)
        session_memory = bool((session or {}).get("memory_enabled") or False)
        if memory_enabled and not session_memory:
            try:
                updated = update_session_memory(
                    req.session_id,
                    user_id=req.user_id,
                    agent_key=agent_key,
                    memory_enabled=True,
                )
                if updated:
                    session_memory = True
            except Exception:
                logger.warning("update session memory flag failed session=%s", req.session_id, exc_info=True)
        memory_enabled = session_memory
        touch_session(req.session_id)
        return req.session_id, memory_enabled

    # No session_id provided, create a new session
    session = create_session(user_id=req.user_id, memory_enabled=memory_enabled, agent_key=agent_key)
    return session["id"], bool(session.get("memory_enabled", False))


def _to_langchain_messages(history: list[dict]) -> list[BaseMessage]:
    result: list[BaseMessage] = []
    for m in history:
        role = m.get("role")
        content = m.get("content", "")
        if role == "user":
            result.append(HumanMessage(content=content))
        elif role == "assistant":
            result.append(AIMessage(content=content))
        else:
            result.append(SystemMessage(content=content))
    return result


def _maybe_load_history(session_id: str | None, *, user_id: str, memory_enabled: bool, agent_key: str | None = None) -> list[BaseMessage]:
    if not memory_enabled or not session_id:
        return []
    history = get_recent_messages(session_id, user_id=user_id, agent_key=agent_key, limit=HISTORY_LIMIT)
    return _to_langchain_messages(history)


async def _load_short_term_history(session_id: str | None, user_id: str, agent_key: str | None = None, limit: int = HISTORY_LIMIT) -> list[BaseMessage]:
    if not session_id:
        return []
    history = get_recent_messages(session_id, user_id=user_id, agent_key=agent_key, limit=limit)
    return _to_langchain_messages(history)


async def _load_mem0_history(
    cfg: RuntimeConfig,
    session_id: str | None,
    user_id: str,
    agent_key: str | None = None,
    query: str | None = None,
) -> list[BaseMessage]:
    client = await get_mem0_client(cfg)
    raw = await load_mem0_history(cfg, session_id, user_id, agent_key, query, client=client)
    messages: list[BaseMessage] = []
    for text in raw:
        content = str(text or "").strip()
        if not content:
            continue
        messages.append(SystemMessage(content=f"[mem0] {content}"))
        if len(messages) >= 5:
            break
    return messages


async def _write_mem0_history(cfg: RuntimeConfig, state: dict) -> None:
    client = await get_mem0_client(cfg)
    await write_mem0_history(cfg, state, client=client)


async def _load_commerce_tools(cfg: RuntimeConfig) -> dict[str, Any]:
    """Load commerce MCP tools from database config or environment variables."""
    # 优先从数据库配置读取
    url = cfg.commerce_mcp_url
    api_key = cfg.commerce_mcp_api_key
    
    # 如果数据库中没有配置，尝试从环境变量读取（向后兼容）
    if not url:
        url = os.getenv("COMMERCE_MCP_URL")
    if not api_key:
        api_key = os.getenv("COMMERCE_MCP_API_KEY")
    
    # 如果仍然没有，尝试从 mcp_servers 列表中查找商城相关的 MCP 服务器
    if not url and cfg.mcp_servers:
        # 查找包含商城相关关键词的 MCP 服务器
        for server_url in cfg.mcp_servers:
            if any(keyword in server_url.lower() for keyword in ["mall", "commerce", "shop", "商城", "mall4j"]):
                url = server_url
                logger.info("Found commerce MCP server from mcp_servers: %s", url)
                break
        # 如果没有找到特定的，使用第一个作为备选（如果只有一个）
        if not url and len(cfg.mcp_servers) == 1:
            url = cfg.mcp_servers[0]
            logger.info("Using first MCP server as commerce MCP: %s", url)
    
    timeout = int(os.getenv("COMMERCE_MCP_TIMEOUT", "5"))
    
    if not url:
        logger.warning("commerce MCP url not configured; skipping tool discovery. Please configure in database or set COMMERCE_MCP_URL environment variable.")
        return {}
    
    result = await load_mcp_tool_objects(
        url,
        api_key=api_key,
        timeout=timeout,
    )
    if result.get("status") != "ok":
        logger.warning("commerce MCP discovery failed: %s", result.get("error"))
        return {}
    logger.info("commerce MCP loaded %s tools from %s", result.get("count"), url)
    return result.get("tools", {})


def _classify_commerce_tools(tools: dict[str, Any]) -> tuple[list[Any], list[Any]]:
    product_tools: list[Any] = []
    order_tools: list[Any] = []
    product_specific: list[Any] = []
    product_generic: list[Any] = []
    for name, tool in tools.items():
        lowered = name.lower()
        if any(key in lowered for key in ["product", "sku", "catalog", "search"]):
            if lowered == "product_search":
                product_generic.append(tool)
            else:
                product_specific.append(tool)
        elif "order" in lowered or "purchase" in lowered:
            order_tools.append(tool)
    # 优先绑定分类工具；存在分类工具时移除通用 product_search，避免误用
    product_tools = product_specific + (product_generic if not product_specific else [])
    return product_tools, order_tools


@app.on_event("startup")
async def on_startup() -> None:
    # load config and tools, but defer graph building until first use
    app.state.runtime_config = load_config()
    checkpointer = await get_checkpointer()
    app.state.checkpointer = checkpointer
    await get_mem0_client(app.state.runtime_config)
    await sync_mem0_custom_instructions(app.state.runtime_config)
    
    # 延迟加载 commerce tools，等待 mall4j-admin 完全启动
    # 使用后台任务异步加载，避免阻塞应用启动
    import asyncio
    async def load_tools_with_retry():
        max_retries = 3
        retry_delay = 5  # 秒
        for attempt in range(max_retries):
            try:
                await asyncio.sleep(retry_delay * attempt)  # 第一次立即尝试，后续延迟
                commerce_tools = await _load_commerce_tools(app.state.runtime_config)
                product_tools, order_tools = _classify_commerce_tools(commerce_tools)
                app.state.commerce_tools = commerce_tools
                app.state.product_tools = product_tools
                app.state.order_tools = order_tools
                if commerce_tools:
                    logger.info("Commerce MCP tools loaded successfully after %d attempt(s)", attempt + 1)
                break
            except Exception as e:
                if attempt < max_retries - 1:
                    logger.warning("Failed to load commerce tools (attempt %d/%d), retrying in %d seconds: %s", 
                                 attempt + 1, max_retries, retry_delay, str(e))
                else:
                    logger.warning("Failed to load commerce tools after %d attempts: %s", max_retries, str(e))
                    # 即使失败也初始化空列表，避免后续代码出错
                    app.state.commerce_tools = {}
                    app.state.product_tools = []
                    app.state.order_tools = []
    
    # 在后台任务中加载工具，不阻塞启动
    asyncio.create_task(load_tools_with_retry())
    
    # 图将在第一次使用时按需构建（通过 get_graph_memory/get_graph_stateless）


@app.on_event("shutdown")
async def on_shutdown() -> None:
    await close_checkpointer()


@app.get("/api/health")
def health() -> dict:
    cfg = get_runtime_config()
    return {"status": "ok", "db": DEFAULT_DB_PATH, "api_base_path": cfg.api_base_path}


@app.get("/api/health/llm")
async def health_llm(cfg: RuntimeConfig = Depends(get_runtime_config)) -> dict:
    if not cfg.llm_api_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="缺少 LLM API Key")

    base_url = cfg.llm_api_base or "https://api.openai.com/v1"
    client = AsyncOpenAI(api_key=cfg.llm_api_key, base_url=base_url)
    try:
        resp = await client.chat.completions.create(
            model=cfg.default_llm_model,
            messages=[{"role": "user", "content": "你好"}],
            max_tokens=8,
        )
        sample = resp.choices[0].message.content if resp.choices else ""
        return {"status": "ok", "model": cfg.default_llm_model, "base": base_url, "sample": sample}
    except Exception as err:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(err)) from err


@app.get("/api/health/langfuse")
async def health_langfuse(cfg: RuntimeConfig = Depends(get_runtime_config)) -> dict:
    if not cfg.langfuse_host:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="未配置 Langfuse Host")
    url = cfg.langfuse_host.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(url)
        if resp.status_code >= 400:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Langfuse 返回 {resp.status_code}")
        return {"status": "ok", "status_code": resp.status_code, "url": url}
    except httpx.RequestError as err:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(err)) from err


@app.post("/api/sessions", response_model=Session)
def create_session_api(payload: SessionCreateRequest):
    memory_enabled = bool(getattr(payload, "memory_enabled", False))
    session = create_session(user_id=payload.user_id, title=payload.title, memory_enabled=memory_enabled)
    session["memory_enabled"] = memory_enabled
    return Session(**session)


@app.get("/api/sessions", response_model=list[Session])
def list_sessions_api(user_id: str, limit: int = 50):
    sessions = list_sessions(user_id=user_id, limit=limit)
    return [Session(**s) for s in sessions]


@app.get("/api/sessions/{session_id}/messages", response_model=list[MessageRecord])
def list_messages_api(
    session_id: str,
    user_id: str,
    limit: int = 50,
    before: int | None = None,
):
    if not ensure_session_owner(session_id, user_id=user_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在或无权限")
    msgs = list_messages(session_id, user_id=user_id, limit=limit, before=before)
    # 返回按时间升序便于渲染
    msgs = sorted(msgs, key=lambda m: m.get("created_at", 0))
    return [MessageRecord(**{k: v for k, v in m.items() if k in {"role", "content", "created_at"}}) for m in msgs]


@app.delete("/api/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session_api(session_id: str, user_id: str):
    ok = delete_session(session_id, user_id=user_id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在或无权限")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/health/mem0")
async def health_mem0(cfg: RuntimeConfig = Depends(get_runtime_config)) -> dict:
    if not cfg.mem0_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="未配置 mem0 地址")
    if not cfg.mem0_token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="未配置 mem0 Token")
    base = cfg.mem0_url.rstrip("/")
    search_url = f"{base}/v1/memories/search/"
    health_candidates = [f"{base}/api/health", f"{base}/health", f"{base}/v1/health"]
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            errors: list[str] = []
            # Primary: real query via search API
            resp = await client.post(
                search_url,
                headers={"Authorization": f"Token {cfg.mem0_token}"},
                json={
                    "query": "你好",
                    "user_id": "health-check",
                    "app_id": "health-check",
                    "output_format": "v1.1",
                },
            )
            try:
                body_preview = resp.text[:500]
            except Exception:  # noqa: BLE001
                body_preview = "<unreadable>"
            if resp.status_code == 401:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="mem0 授权失败 (401)")
            if resp.status_code < 400:
                try:
                    data = resp.json()
                except Exception:  # noqa: BLE001
                    data = {}
                hit_count = len(data.get("results", data if isinstance(data, list) else []))
                return {
                    "status": "ok",
                    "status_code": resp.status_code,
                    "url": search_url,
                    "hits": hit_count,
                    "body_preview": body_preview,
                }
            errors.append(f"{search_url} => {resp.status_code} body={body_preview}")

            # Fallback: probe health endpoints
            for url in health_candidates:
                resp_h = await client.get(url, headers={"Authorization": f"Bearer {cfg.mem0_token}"})
                try:
                    body_h = resp_h.text[:200]
                except Exception:  # noqa: BLE001
                    body_h = "<unreadable>"
                if resp_h.status_code == 401:
                    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="mem0 授权失败 (401)")
                if resp_h.status_code < 400:
                    return {
                        "status": "ok",
                        "status_code": resp_h.status_code,
                        "url": url,
                        "mode": "health",
                        "body_preview": body_h,
                    }
                errors.append(f"{url} => {resp_h.status_code} body={body_h}")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="; ".join(errors) or "mem0 不可达")
    except httpx.RequestError as err:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(err)) from err


@app.get("/api/mcp/health")
async def mcp_health_proxy(mcp_url: str):
    """代理 MCP 服务器的健康检查请求"""
    try:
        url = mcp_url.rstrip("/")
        health_url = f"{url}/health"
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(health_url)
            if resp.status_code >= 400:
                raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"MCP 服务器返回 {resp.status_code}")
            return {"status": "ok", "status_code": resp.status_code, "url": health_url}
    except httpx.RequestError as err:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(err)) from err


@app.get("/api/mcp/tools")
async def mcp_tools_proxy(mcp_url: str, api_key: str | None = None, timeout: int = 5):
    """按照 MCP 规范发现并返回工具列表"""
    try:
        result = await discover_mcp_tools(mcp_url, api_key=api_key, timeout=timeout)
        if result["status"] == "error":
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=result.get("error", "无法发现工具")
            )
        return {"tools": result["tools"]}
    except HTTPException:
        raise
    except Exception as err:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(err)) from err


@app.get("/api/config", response_model=ConfigPayload)
def read_config(cfg: RuntimeConfig = Depends(get_runtime_config)) -> RuntimeConfig:
    cfg.mem0_custom_instructions = normalize_mem0_instructions(cfg.mem0_custom_instructions)
    return cfg


@app.post("/api/config", response_model=ConfigPayload)
async def write_config(payload: ConfigPayload) -> RuntimeConfig:
    cfg = RuntimeConfig(**payload.model_dump())
    cfg.mem0_custom_instructions = normalize_mem0_instructions(cfg.mem0_custom_instructions)
    save_config(cfg)

    # 自动发现商城 MCP 工具（真实服务）
    commerce_tools = await _load_commerce_tools(cfg)
    product_tools, order_tools = _classify_commerce_tools(commerce_tools)
    if commerce_tools:
        logger.info(
            "配置更新：加载到 %s 个商城 MCP 工具 (product=%s, order=%s)",
            len(commerce_tools),
            len(product_tools),
            len(order_tools),
        )

    # 自动发现其他 MCP 服务器的工具（仅枚举，不做绑定）
    if cfg.mcp_servers:
        logger.info(f"自动发现 {len(cfg.mcp_servers)} 个 MCP 服务器的工具...")
        for server_url in cfg.mcp_servers:
            try:
                result = await discover_mcp_tools(server_url)
                if result["status"] == "ok":
                    logger.info(f"MCP 服务器 {server_url}: 发现 {result['count']} 个工具")
                else:
                    logger.warning(f"MCP 服务器 {server_url}: 工具发现失败 - {result.get('error', 'unknown')}")
            except Exception as e:
                logger.warning(f"MCP 服务器 {server_url}: 工具发现异常 - {e}")
    app.state.runtime_config = cfg
    checkpointer = getattr(app.state, "checkpointer", None)
    if checkpointer is None:
        checkpointer = await get_checkpointer()
        app.state.checkpointer = checkpointer
    _build_graphs(cfg, product_tools, order_tools, checkpointer)
    app.state.commerce_tools = commerce_tools
    app.state.product_tools = product_tools
    app.state.order_tools = order_tools
    await sync_mem0_custom_instructions(cfg)
    return cfg


def _chunk_text(text: str, size: int = 8) -> list[str]:
    tokens = text.split()
    chunks = []
    current = []
    for tok in tokens:
        current.append(tok)
        if len(current) >= size:
            chunks.append(" ".join(current))
            current = []
    if current:
        chunks.append(" ".join(current))
    if not chunks:
        chunks.append(text)
    return chunks


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest, cfg: RuntimeConfig = Depends(get_runtime_config)):
    tracer = getattr(app.state, "langfuse", None)
    trace_id = req.trace_id or str(uuid.uuid4())
    agent_id = DEFAULT_AGENT_ID
    session_id, memory_enabled = _ensure_session(req)
    graph = get_graph_memory() if memory_enabled else get_graph_stateless()
    history_messages = _maybe_load_history(session_id, user_id=req.user_id, memory_enabled=memory_enabled)
    logger.info(
        "/api/chat/stream user=%s session=%s agent=%s trace=%s tracer=%s",
        req.user_id,
        session_id,
        agent_id,
        trace_id,
        bool(tracer),
    )

    add_message(session_id=session_id, user_id=req.user_id, role="user", content=req.message)

    model_name = cfg.default_llm_model
    route = "clarify"
    route_reason = None
    full_content = ""
    result_messages = None
    err_text: str | None = None

    async def event_gen() -> AsyncGenerator[str, None]:
        nonlocal route, route_reason, full_content, result_messages, err_text
        
        # Always send session event with session_id (either newly created or provided)
        # This ensures the client always receives the session_id from chatbot
        yield ServerSentEvent(event="session", data=session_id)
        
        try:
            # Use streaming version
            if memory_enabled:
                stream_func = run_once_memory_stream
            else:
                stream_func = run_once_stateless_stream
            
            # Track if we've sent route info
            route_sent = False
            
            async for event in stream_func(
                graph=graph,
                user_id=req.user_id,
                session_id=session_id,
                agent_id=agent_id,
                trace_id=trace_id,
                message=req.message,
                runtime_config=req.runtime_config,
                history=history_messages,
                callbacks=[tracer] if tracer else None,
            ):
                event_type = event.get("type")
                
                if event_type == "token":
                    # Stream individual tokens
                    token_content = event.get("content", "")
                    if token_content:
                        full_content += token_content
                        
                        # Send route info with first token if not sent yet
                        if not route_sent:
                            route = event.get("route", "clarify")
                            route_reason = event.get("route_reason")
                            route_sent = True
                        
                        # Simplified chunk structure - only essential fields
                        chunk = {
                            "choices": [
                                {
                                    "delta": {"content": token_content},
                                    "finish_reason": None,
                                }
                            ],
                        }
                        # 移除 route 字段，前端不需要
                        # 将字典转换为 JSON 字符串，EventSourceResponse 会自动添加 data: 前缀
                        yield _dump(chunk)
                
                elif event_type == "done":
                    # Final event with complete result
                    full_content = event.get("content", full_content)
                    route = event.get("route", route)
                    route_reason = event.get("route_reason", route_reason)
                    result_messages = event.get("messages", [])
                    
                    # Send final chunk with simplified structure
                    chunk = {
                        "choices": [
                            {
                                "delta": {},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                    # 移除 route 字段，前端不需要
                    yield _dump(chunk)
                    yield "[DONE]"
            
            # Persist conversation to local session store after streaming completes
            if full_content:
                try:
                    add_message(session_id=session_id, user_id=req.user_id, role="assistant", content=full_content)
                    try:
                        update_session_summary(session_id, user_id=req.user_id)
                    except Exception:
                        pass
                except Exception as e:
                    logger.warning("Failed to persist after streaming: %s", e, exc_info=True)
        
        except Exception as err:  # noqa: BLE001
            logger.exception("/api/chat/stream failed")
            err_text = str(err)
            # Simplified error response - only essential fields
            yield _dump({"error": err_text})
            yield "[DONE]"

    return EventSourceResponse(event_gen(), headers={"X-Session-ID": session_id, "X-Trace-ID": trace_id})


@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    tracer = getattr(app.state, "langfuse", None)
    trace_id = req.trace_id or str(uuid.uuid4())
    agent_id = DEFAULT_AGENT_ID
    session_id, memory_enabled = _ensure_session(req)
    graph = get_graph_memory() if memory_enabled else get_graph_stateless()
    history_messages = _maybe_load_history(session_id, user_id=req.user_id, memory_enabled=memory_enabled)
    logger.info(
        "/api/chat user=%s session=%s agent=%s trace=%s tracer=%s",
        req.user_id,
        session_id,
        agent_id,
        trace_id,
        bool(tracer),
    )

    add_message(session_id=session_id, user_id=req.user_id, role="user", content=req.message)

    try:
        if memory_enabled:
            result = await run_once_memory(
                graph=graph,
                user_id=req.user_id,
                session_id=session_id,
                agent_id=agent_id,
                trace_id=trace_id,
                message=req.message,
                runtime_config=req.runtime_config,
                history=history_messages,
                callbacks=[tracer] if tracer else None,
            )
        else:
            result = await run_once_stateless(
                graph=graph,
                user_id=req.user_id,
                session_id=session_id,
                agent_id=agent_id,
                trace_id=trace_id,
                message=req.message,
                runtime_config=req.runtime_config,
                history=history_messages,
                callbacks=[tracer] if tracer else None,
            )
    except Exception as err:  # noqa: BLE001
        logger.exception("/api/chat failed")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(err)) from err

    content = result.get("content", "")
    route = result.get("route", "clarify")
    add_message(session_id=session_id, user_id=req.user_id, role="assistant", content=content)
    try:
        update_session_summary(session_id, user_id=req.user_id)
    except Exception:
        pass
    return ChatResponse(content=content, session_id=session_id, route=route)


@app.post("/ext/v1/chat", response_model=ChatResponse, tags=["external"])
async def external_chat(req: ChatRequest, api_key: str = Depends(external_auth)):
    tracer = getattr(app.state, "langfuse", None)
    trace_id = req.trace_id or str(uuid.uuid4())
    agent_id = api_key
    session_id, memory_enabled = _ensure_session(req, agent_key=api_key)
    graph = get_graph_memory() if memory_enabled else get_graph_stateless()
    history_messages = _maybe_load_history(session_id, user_id=req.user_id, memory_enabled=memory_enabled, agent_key=api_key)
    logger.info(
        "/ext/v1/chat user=%s session=%s agent=%s trace=%s tracer=%s",
        req.user_id,
        session_id,
        agent_id,
        trace_id,
        bool(tracer),
    )

    add_message(session_id=session_id, user_id=req.user_id, role="user", content=req.message)

    try:
        if memory_enabled:
            result = await run_once_memory(
                graph=graph,
                user_id=req.user_id,
                session_id=session_id,
                agent_id=agent_id,
                trace_id=trace_id,
                message=req.message,
                runtime_config=req.runtime_config,
                history=history_messages,
                callbacks=[tracer] if tracer else None,
            )
        else:
            result = await run_once_stateless(
                graph=graph,
                user_id=req.user_id,
                session_id=session_id,
                agent_id=agent_id,
                trace_id=trace_id,
                message=req.message,
                runtime_config=req.runtime_config,
                history=history_messages,
                callbacks=[tracer] if tracer else None,
            )
    except Exception as err:  # noqa: BLE001
        logger.exception("/ext/v1/chat failed")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(err)) from err

    content = result.get("content", "")
    route = result.get("route", "clarify")
    add_message(session_id=session_id, user_id=req.user_id, role="assistant", content=content)
    try:
        update_session_summary(session_id, user_id=req.user_id, agent_key=api_key)
    except Exception:
        pass
    return ChatResponse(content=content, session_id=session_id, route=route)


@app.get("/api/api-keys", response_model=list[ApiKeyResponse], tags=["api-keys"])
def list_api_keys_endpoint():
    """List all API keys."""
    keys = list_api_keys()
    return [ApiKeyResponse(**k) for k in keys]


@app.post("/api/api-keys", response_model=ApiKeyResponse, tags=["api-keys"])
def create_api_key_endpoint(payload: ApiKeyCreateRequest):
    """Create a new API key."""
    key_data = create_api_key(name=payload.name, description=payload.description)
    return ApiKeyResponse(**key_data)


@app.delete("/api/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["api-keys"])
def delete_api_key_endpoint(key_id: str):
    """Delete (deactivate) an API key."""
    ok = delete_api_key(key_id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API 密钥不存在")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/api/api-keys/{key_id}/activate", tags=["api-keys"])
def activate_api_key_endpoint(key_id: str, active: bool = True):
    """Activate or deactivate an API key."""
    ok = activate_api_key(key_id, active=active)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API 密钥不存在")
    return {"status": "ok", "active": active}


@app.post("/ext/v1/chat/stream", tags=["external"])
async def external_chat_stream(req: ChatRequest, api_key: str = Depends(external_auth)):
    tracer = getattr(app.state, "langfuse", None)
    trace_id = req.trace_id or str(uuid.uuid4())
    agent_id = api_key
    cfg = get_runtime_config()
    session_id, memory_enabled = _ensure_session(req, agent_key=api_key)
    graph = get_graph_memory() if memory_enabled else get_graph_stateless()
    history_messages = _maybe_load_history(session_id, user_id=req.user_id, memory_enabled=memory_enabled, agent_key=api_key)
    logger.info(
        "/ext/v1/chat/stream user=%s session=%s agent=%s trace=%s tracer=%s",
        req.user_id,
        session_id,
        agent_id,
        trace_id,
        bool(tracer),
    )

    add_message(session_id=session_id, user_id=req.user_id, role="user", content=req.message)

    model_name = cfg.default_llm_model
    route = "clarify"
    route_reason = None
    full_content = ""
    result_messages = None
    err_text: str | None = None

    async def event_gen() -> AsyncGenerator[str, None]:
        nonlocal route, route_reason, full_content, result_messages, err_text
        
        # Always send session event with session_id (either newly created or provided)
        # This ensures the client always receives the session_id from chatbot
        yield ServerSentEvent(event="session", data=session_id)
        
        try:
            # Use streaming version
            if memory_enabled:
                stream_func = run_once_memory_stream
            else:
                stream_func = run_once_stateless_stream
            
            # Track if we've sent route info
            route_sent = False
            
            async for event in stream_func(
                graph=graph,
                user_id=req.user_id,
                session_id=session_id,
                agent_id=agent_id,
                trace_id=trace_id,
                message=req.message,
                runtime_config=req.runtime_config,
                history=history_messages,
                callbacks=[tracer] if tracer else None,
            ):
                event_type = event.get("type")
                
                if event_type == "token":
                    # Stream individual tokens
                    token_content = event.get("content", "")
                    if token_content:
                        full_content += token_content
                        
                        # Send route info with first token if not sent yet
                        if not route_sent:
                            route = event.get("route", "clarify")
                            route_reason = event.get("route_reason")
                            route_sent = True
                        
                        # Simplified chunk structure - only essential fields
                        chunk = {
                            "choices": [
                                {
                                    "delta": {"content": token_content},
                                    "finish_reason": None,
                                }
                            ],
                        }
                        # 移除 route 字段，前端不需要
                        # 将字典转换为 JSON 字符串，EventSourceResponse 会自动添加 data: 前缀
                        yield _dump(chunk)
                
                elif event_type == "done":
                    # Final event with complete result
                    full_content = event.get("content", full_content)
                    route = event.get("route", route)
                    route_reason = event.get("route_reason", route_reason)
                    result_messages = event.get("messages", [])
                    
                    # Send final chunk with simplified structure
                    chunk = {
                        "choices": [
                            {
                                "delta": {},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                    # 移除 route 字段，前端不需要
                    yield _dump(chunk)
                    yield "[DONE]"
            
            # Persist conversation to local session store after streaming completes
            if full_content:
                try:
                    add_message(session_id=session_id, user_id=req.user_id, role="assistant", content=full_content)
                    try:
                        update_session_summary(session_id, user_id=req.user_id, agent_key=api_key)
                    except Exception:
                        pass
                except Exception as e:
                    logger.warning("Failed to persist after streaming: %s", e, exc_info=True)
        
        except Exception as err:  # noqa: BLE001
            logger.exception("/ext/v1/chat/stream failed")
            err_text = str(err)
            # Simplified error response - only essential fields
            yield _dump({"error": err_text})
            yield "[DONE]"

    return EventSourceResponse(event_gen(), headers={"X-Session-ID": session_id, "X-Trace-ID": trace_id})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.getenv("PORT", 8000)), reload=True)
