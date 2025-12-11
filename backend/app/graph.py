from __future__ import annotations

import asyncio
import json
import logging
from typing import Awaitable, Callable, Dict, List, Literal, NotRequired, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition


logger = logging.getLogger(__name__)

# Global queue for streaming tokens from nodes to API layer
_streaming_queue: dict[str, asyncio.Queue] = {}


class GraphState(TypedDict):
    messages: list[BaseMessage]
    route: Literal["product", "order", "clarify"]
    route_reason: NotRequired[str]
    intent_analysis: NotRequired[dict]
    intent_summary: NotRequired[str]
    user_id: str
    session_id: str
    agent_id: str
    memory_enabled: bool
    trace_id: str
    runtime_config: dict


def make_memory_recall(
    *,
    load_short: Callable[[str | None, str, str | None], Awaitable[List[BaseMessage]]],
    load_long: Callable[[str | None, str, str | None, str | None], Awaitable[List[BaseMessage]]],
    short_limit: int = 10,
):
    async def _recall(state: GraphState) -> GraphState:
        session_id = state.get("session_id")
        user_id = state.get("user_id")
        agent_key = state.get("agent_id")
        base_msgs = state.get("messages", []) or []

        should_load_short = len(base_msgs) <= 1

        short_msgs: list[BaseMessage] = []
        if should_load_short and session_id and user_id:
            short_msgs = await load_short(session_id, user_id, agent_key)
            if len(short_msgs) > short_limit:
                short_msgs = short_msgs[-short_limit:]

        long_msgs: list[BaseMessage] = []
        last_user_text = ""
        for msg in reversed(base_msgs):
            role = getattr(msg, "type", getattr(msg, "role", ""))
            if role in {"human", "user"}:
                last_user_text = getattr(msg, "content", "")
                break
        long_msgs = await load_long(session_id, user_id, agent_key, last_user_text)
        # Log mem0 recall for tracing/inspection (but don't store in state to avoid redundancy)
        if long_msgs:
            try:
                preview = [getattr(m, "content", "") for m in long_msgs]
                logger.info("mem0_recall user=%s session=%s count=%s preview=%s", user_id, session_id, len(long_msgs), _preview(" | ".join(preview), 200))
            except Exception:
                logger.info("mem0_recall user=%s session=%s count=%s", user_id, session_id, len(long_msgs))

        available = max(short_limit - len(short_msgs), 0)
        merged = list(short_msgs)
        if available > 0 and long_msgs:
            merged.extend(long_msgs[-available:])

        # Filter out any existing mem0 messages from base_msgs to avoid duplication
        # mem0 messages are marked with [mem0] prefix in system messages
        filtered_base_msgs = []
        for msg in base_msgs:
            content = getattr(msg, "content", "") or ""
            role = getattr(msg, "type", getattr(msg, "role", "")) or ""
            # Skip mem0 messages that are already in merged (long_msgs)
            if role == "system" and "[mem0]" in content:
                # This is a mem0 message, skip it to avoid duplication
                continue
            filtered_base_msgs.append(msg)

        # prompt_messages 仅供 Agent 节点使用（含记忆召回，不含工具消息）；messages 保留原始流用于 ToolNode
        # Note: merged already contains mem0 recall (long_msgs), so we filter out mem0 from base_msgs
        non_tool_msgs = [m for m in filtered_base_msgs if getattr(m, "type", getattr(m, "role", "")) != "tool"]
        state["prompt_messages"] = merged + non_tool_msgs
        state["messages"] = merged + filtered_base_msgs
        logger.info(
            "memory_recall user=%s session=%s short=%s long=%s merged=%s",
            user_id,
            session_id,
            len(short_msgs),
            len(long_msgs),
            len(state["messages"]),
        )
        return state

    return _recall


def make_memory_write(*, write_long: Callable[[GraphState], Awaitable[None]]):
    async def _write(state: GraphState) -> GraphState:
        try:
            await write_long(state)
        except Exception:
            logger.warning("memory_write long-term failed", exc_info=True)
        return state

    return _write


def _route_selector(state: GraphState) -> Literal["product", "order", "clarify"]:
    return state.get("route", "clarify")


def _normalize_route(raw: str | None) -> Literal["product", "order", "clarify"]:
    if not raw:
        return "clarify"
    text = str(raw).strip().lower()
    if text.startswith("product"):
        return "product"
    if text.startswith("order"):
        return "order"
    if text.startswith("clarify"):
        return "clarify"
    # also accept minimal p/o to allow LLM short answers
    if text.startswith("p"):
        return "product"
    if text.startswith("o"):
        return "order"
    return "clarify"


def _conversation_type_for_route(route: str | None) -> str | None:
    if route == "order":
        return "support"
    if route == "product":
        return "sales"
    if route == "clarify":
        return "guide"
    return None


def _latest_human_text(messages: list[BaseMessage]) -> str:
    """Return the most recent human/user message content for prompting."""
    for msg in reversed(messages or []):
        role = getattr(msg, "type", getattr(msg, "role", ""))
        if role in {"human", "user"}:
            return getattr(msg, "content", "") or ""
    return (messages[-1].content if messages else "") or ""


def _recent_tool_results(messages: list[BaseMessage], limit: int = 2) -> list[str]:
    """Collect recent tool outputs to avoid repeated tool calls."""
    results: list[str] = []
    for msg in reversed(messages or []):
        role = getattr(msg, "type", getattr(msg, "role", ""))
        if role == "tool":
            content = getattr(msg, "content", "")
            if content:
                results.append(str(content))
            if len(results) >= limit:
                break
    results.reverse()
    return results


def _history_summary(messages: list[BaseMessage], *, separate_mem0: bool = True) -> str:
    """Render prior turns as a short text block for prompts.
    
    Args:
        messages: List of messages to summarize
        separate_mem0: If True, separate mem0 (long-term) memories from conversation history
    """
    if not messages:
        return "(无历史)"
    
    # Separate messages by type
    conversation_turns: list[tuple[str, str]] = []  # List of (role, content) pairs
    mem0_memories: list[str] = []  # Long-term memories from mem0
    
    for m in messages:
        role = getattr(m, "type", getattr(m, "role", "")) or ""
        content = getattr(m, "content", "") or ""
        
        # Check if this is a mem0 memory (long-term memory)
        if separate_mem0 and role == "system" and "[mem0]" in content:
            # Extract the memory content (remove [mem0] prefix)
            # Handle both "[mem0] content" and "[mem0]content" formats
            if content.startswith("[mem0]"):
                memory_content = content[6:].strip()
            elif content.startswith("[mem0] "):
                memory_content = content[7:].strip()
            else:
                # Find [mem0] and extract after it
                idx = content.find("[mem0]")
                memory_content = content[idx + 6:].strip()
            if memory_content:
                mem0_memories.append(memory_content)
        else:
            # Regular conversation message
            if role in {"human", "user", "assistant", "ai"}:
                conversation_turns.append((role, content))
    
    # Build summary parts
    parts: list[str] = []
    
    # Add long-term memories section if any
    if mem0_memories:
        # Deduplicate and limit mem0 memories
        unique_mem0 = []
        seen = set()
        for mem in mem0_memories:
            mem_lower = mem.lower()
            if mem_lower not in seen:
                seen.add(mem_lower)
                unique_mem0.append(mem)
        if unique_mem0:
            parts.append("长期记忆（用户偏好）：" + " | ".join(unique_mem0[:5]))  # Limit to 5 most recent
    
    # Add conversation history by turns
    if conversation_turns:
        # Group by turns (user message + assistant response)
        turns: list[list[tuple[str, str]]] = []
        current_turn: list[tuple[str, str]] = []
        
        for role, content in conversation_turns:
            if role in {"human", "user"}:
                # Start a new turn (close previous turn if exists)
                if current_turn:
                    turns.append(current_turn)
                current_turn = [(role, content)]
            elif role in {"assistant", "ai"}:
                if current_turn:
                    # Add assistant response to current turn
                    current_turn.append((role, content))
                    turns.append(current_turn)
                    current_turn = []
                else:
                    # Orphan assistant message (shouldn't happen, but handle it)
                    turns.append([(role, content)])
        
        # Add last turn if incomplete (user message without response)
        if current_turn:
            turns.append(current_turn)
        
        # Format turns (keep last 5 turns, in chronological order)
        turn_parts: list[str] = []
        for turn in turns[-5:]:  # Keep last 5 turns (most recent)
            turn_str_parts: list[str] = []
            for role, content in turn:
                prefix = "U:" if role in {"human", "user"} else "A:"
                # Truncate long content for readability
                content_preview = content[:100] + "..." if len(content) > 100 else content
                turn_str_parts.append(f"{prefix}{content_preview}")
            if turn_str_parts:
                turn_parts.append(" | ".join(turn_str_parts))
        
        if turn_parts:
            # Show turns in chronological order (oldest first, newest last)
            parts.append("近期对话（按时间顺序）：\n" + "\n".join(turn_parts))
    
    if not parts:
        return "(无历史)"
    
    return "\n".join(parts)


def _preview(text: str, limit: int = 120) -> str:
    """Shorten long text for logging to avoid noisy output."""
    s = str(text) if text is not None else ""
    return s if len(s) <= limit else f"{s[:limit]}... ({len(s)} chars)"


def intent_analysis_node(llm):
    """详细分析用户意图，提取实体信息，判断意图类型和置信度。"""
    def _inner(state: GraphState) -> GraphState:
        user_msg = state["messages"][-1].content if state["messages"] else ""
        
        prompt = [
            SystemMessage(
                content=(
                    "你是一个专业的意图识别专家。请详细分析用户的输入，识别用户意图、提取关键实体信息，并判断是否需要澄清。\n\n"
                    "## 意图分类体系\n\n"
                    "### 商品相关意图（product_query）\n"
                    "- 商品查询：询问商品信息、规格、参数、详情等\n"
                    "- 商品推荐：请求推荐商品、寻找合适的商品等\n"
                    "- 商品比较：比较不同商品、询问差异等\n"
                    "- 库存查询：询问商品是否有货、库存数量等\n"
                    "- 价格查询：询问商品价格、优惠信息等\n"
                    "- 隐式商品查询：如\"我喜欢的手机\"、\"我想买的电脑\"、\"适合我的商品\"等，应识别为商品查询\n\n"
                    "### 订单相关意图（order_query）\n"
                    "- 订单查询：查询订单状态、订单详情等\n"
                    "- 售后申请：申请退货、换货、维修等\n"
                    "- 物流查询：查询物流信息、配送状态等\n"
                    "- 订单取消：取消订单、申请退款等\n"
                    "- 订单修改：修改订单信息、地址等\n\n"
                    "### 通用意图\n"
                    "- 问候：打招呼、寒暄等\n"
                    "- 闲聊：非业务相关的对话\n"
                    "- 其他：无法归类的意图\n\n"
                    "## 实体提取规则\n"
                    "从用户输入中提取以下实体信息：\n"
                    "- product_name: 商品名称（如\"手机\"、\"电脑\"、\"耳机\"等）\n"
                    "- brand: 品牌名称（如\"苹果\"、\"华为\"等）\n"
                    "- model: 型号或规格\n"
                    "- order_id: 订单号\n"
                    "- price_range: 价格区间或预算\n"
                    "- features: 商品特性或需求（如\"拍照好\"、\"续航长\"等）\n"
                    "- user_preference: 用户偏好（如\"我喜欢的\"、\"适合我的\"等）\n\n"
                    "## 输出格式\n"
                    "请以 JSON 格式输出分析结果，格式如下：\n"
                    "{\n"
                    '  "intent_type": "product_query|order_query|greeting|other",\n'
                    '  "intent_category": "商品查询|商品推荐|订单查询|售后申请|问候|其他",\n'
                    '  "confidence": 0.0-1.0之间的浮点数，表示识别置信度,\n'
                    '  "entities": {\n'
                    '    "product_name": "提取的商品名称，如\"手机\"，没有则为null",\n'
                    '    "brand": "提取的品牌名称，没有则为null",\n'
                    '    "model": "提取的型号，没有则为null",\n'
                    '    "order_id": "提取的订单号，没有则为null",\n'
                    '    "price_range": "提取的价格区间，没有则为null",\n'
                    '    "features": ["特性1", "特性2"],\n'
                    '    "user_preference": "用户偏好描述，没有则为null"\n'
                    '  },\n'
                    '  "needs_clarification": true|false，是否需要更多信息才能完成请求,\n'
                    '  "clarification_points": ["需要澄清的问题1", "需要澄清的问题2"]，如果needs_clarification为false则为空数组\n'
                    "}\n\n"
                    "## 重要提示\n"
                    "1. 对于隐式商品查询（如\"我喜欢的手机是什么？\"、\"我想买的电脑\"），必须识别为 product_query，intent_category 为\"商品查询\"\n"
                    "2. 如果用户提到商品相关词汇（如\"手机\"、\"电脑\"、\"商品\"等），即使表达不明确，也应识别为商品相关意图\n"
                    "3. 置信度应基于意图的明确程度：明确的意图（如\"查询订单12345\"）置信度应接近1.0，模糊的意图（如\"帮我看看\"）置信度应较低\n"
                    "4. 只有当用户意图完全不明确或需要关键信息（如订单号）时，才设置 needs_clarification 为 true\n"
                    "5. 只输出 JSON，不要添加任何其他文本或解释"
                )
            ),
            HumanMessage(content=f"用户输入：{user_msg}"),
        ]
        
        intent_analysis = {
            "intent_type": "other",
            "intent_category": "其他",
            "confidence": 0.0,
            "entities": {},
            "needs_clarification": True,
            "clarification_points": []
        }
        intent_summary = "无法识别用户意图"
        
        try:
            ai = llm.invoke(prompt)
            content = ai.content if isinstance(ai, AIMessage) else str(ai)
            
            # 尝试解析 JSON 响应
            # 移除可能的 markdown 代码块标记
            content_clean = content.strip()
            if content_clean.startswith("```json"):
                content_clean = content_clean[7:]
            elif content_clean.startswith("```"):
                content_clean = content_clean[3:]
            if content_clean.endswith("```"):
                content_clean = content_clean[:-3]
            content_clean = content_clean.strip()
            
            try:
                parsed = json.loads(content_clean)
                intent_analysis = parsed
                
                # 生成文本摘要
                intent_type = parsed.get("intent_type", "other")
                intent_category = parsed.get("intent_category", "其他")
                confidence = parsed.get("confidence", 0.0)
                entities = parsed.get("entities", {})
                
                summary_parts = [f"意图类型：{intent_category}（置信度：{confidence:.2f}）"]
                
                # 添加实体信息
                entity_parts = []
                if entities.get("product_name"):
                    entity_parts.append(f"商品：{entities['product_name']}")
                if entities.get("brand"):
                    entity_parts.append(f"品牌：{entities['brand']}")
                if entities.get("order_id"):
                    entity_parts.append(f"订单号：{entities['order_id']}")
                if entities.get("price_range"):
                    entity_parts.append(f"价格区间：{entities['price_range']}")
                
                if entity_parts:
                    summary_parts.append("实体信息：" + "，".join(entity_parts))
                
                if parsed.get("needs_clarification"):
                    clarification_points = parsed.get("clarification_points", [])
                    if clarification_points:
                        summary_parts.append("需要澄清：" + "；".join(clarification_points))
                
                intent_summary = " | ".join(summary_parts)
                
            except json.JSONDecodeError:
                logger.warning("intent_analysis_node: Failed to parse JSON response: %s", _preview(content))
                # 如果 JSON 解析失败，尝试从文本中提取关键信息
                content_lower = content.lower()
                if any(k in content_lower for k in ["product", "商品", "手机", "电脑", "推荐", "查询"]):
                    intent_analysis["intent_type"] = "product_query"
                    intent_analysis["intent_category"] = "商品查询"
                    intent_analysis["confidence"] = 0.6
                elif any(k in content_lower for k in ["order", "订单", "售后", "物流"]):
                    intent_analysis["intent_type"] = "order_query"
                    intent_analysis["intent_category"] = "订单查询"
                    intent_analysis["confidence"] = 0.6
                intent_summary = f"解析失败，从文本推断：{intent_analysis['intent_category']}"
        except Exception as e:
            logger.warning("intent_analysis_node: Exception during intent analysis: %s", e, exc_info=True)
            # 使用启发式规则作为兜底
            lowered = str(user_msg).lower()
            if any(k in lowered for k in ["order", "订单", "售后", "物流"]):
                intent_analysis["intent_type"] = "order_query"
                intent_analysis["intent_category"] = "订单查询"
                intent_analysis["confidence"] = 0.5
            elif any(k in lowered for k in ["product", "商品", "手机", "电脑", "型号", "库存", "price", "价格", "推荐", "喜欢", "想买"]):
                intent_analysis["intent_type"] = "product_query"
                intent_analysis["intent_category"] = "商品查询"
                intent_analysis["confidence"] = 0.5
            intent_summary = f"异常处理，推断为：{intent_analysis['intent_category']}"
        
        logger.info(
            "intent_analysis_node user_msg=%s intent_type=%s category=%s confidence=%.2f",
            user_msg,
            intent_analysis.get("intent_type"),
            intent_analysis.get("intent_category"),
            intent_analysis.get("confidence", 0.0)
        )
        
        state["intent_analysis"] = intent_analysis
        state["intent_summary"] = intent_summary
        return state
    
    return _inner


def router_node(llm):
    """基于意图分析结果进行路由决策。"""
    def _inner(state: GraphState) -> GraphState:
        user_msg = state["messages"][-1].content if state["messages"] else ""
        intent_analysis = state.get("intent_analysis")
        
        route: Literal["product", "order", "clarify"] = "clarify"
        reason = "default"
        
        # 优先使用意图分析结果
        if intent_analysis:
            intent_type = intent_analysis.get("intent_type", "")
            confidence = intent_analysis.get("confidence", 0.0)
            needs_clarification = intent_analysis.get("needs_clarification", True)
            
            # 如果置信度足够高且不需要澄清，直接路由
            if confidence >= 0.6 and not needs_clarification:
                if intent_type == "product_query":
                    route = "product"
                    reason = f"intent_analysis-product-{intent_analysis.get('intent_category', '商品查询')}"
                elif intent_type == "order_query":
                    route = "order"
                    reason = f"intent_analysis-order-{intent_analysis.get('intent_category', '订单查询')}"
                else:
                    # 其他意图（问候、闲聊等）也需要澄清
                    route = "clarify"
                    reason = f"intent_analysis-other-{intent_analysis.get('intent_category', '其他')}"
            elif confidence >= 0.5:
                # 置信度中等，根据意图类型路由，但可能需要后续澄清
                if intent_type == "product_query":
                    route = "product"
                    reason = f"intent_analysis-product-medium-{intent_analysis.get('intent_category', '商品查询')}"
                elif intent_type == "order_query":
                    route = "order"
                    reason = f"intent_analysis-order-medium-{intent_analysis.get('intent_category', '订单查询')}"
                else:
                    route = "clarify"
                    reason = f"intent_analysis-other-medium-{intent_analysis.get('intent_category', '其他')}"
            else:
                # 置信度低，需要澄清
                route = "clarify"
                reason = f"intent_analysis-low-confidence-{intent_analysis.get('intent_category', '其他')}"
        
        # 如果意图分析结果不可用或路由仍为 clarify，使用启发式规则作为兜底
        if route == "clarify" and not intent_analysis:
            lowered = str(user_msg).lower()
            if any(k in lowered for k in ["order", "订单", "售后", "物流"]):
                route = "order"
                reason = "heuristic-order"
            elif any(k in lowered for k in ["product", "商品", "型号", "库存", "price", "价格", "手机", "电脑", "推荐", "喜欢", "想买"]):
                route = "product"
                reason = "heuristic-product"
            else:
                reason = "heuristic-clarify"
        
        logger.info(
            "router_node user_msg=%s route=%s reason=%s intent_analysis=%s",
            user_msg,
            route,
            reason,
            state.get("intent_summary", "N/A")
        )
        
        state["route"] = route
        state["route_reason"] = reason
        state["conversation_type"] = _conversation_type_for_route(route)
        return state

    return _inner


def _get_tool_schema_properties(tool: BaseTool) -> dict:
    """获取工具的 schema 属性定义"""
    schema_properties = {}
    args_schema = getattr(tool, "args_schema", None)
    if args_schema is not None:
        try:
            if hasattr(args_schema, "model_json_schema"):
                schema = args_schema.model_json_schema()
            elif hasattr(args_schema, "schema"):
                schema = args_schema.schema()
            else:
                return {}
            
            # 提取 properties 和 required 字段
            schema_properties = {
                "properties": schema.get("properties", {}),
                "required": schema.get("required", []),
            }
        except Exception as e:
            logger.warning("Failed to get schema for tool %s: %s", tool.name, e)
    return schema_properties


def _filter_tool_args(tool: BaseTool, args: dict, product_keywords: list = None) -> dict:
    """
    根据工具 schema 过滤参数，只保留工具定义的参数
    验证必填参数（如 keyword）不能为空字符串
    """
    if not isinstance(args, dict):
        logger.warning("tool %s: args is not a dict: %s", tool.name, type(args))
        return {}
    
    # 获取工具 schema
    schema_info = _get_tool_schema_properties(tool)
    schema_properties = schema_info.get("properties", {})
    required_fields = schema_info.get("required", [])
    
    # 如果没有 schema，保留所有参数（向后兼容）
    if not schema_properties:
        logger.debug("tool %s: no schema properties, keeping all args", tool.name)
        filtered_args = args.copy()
    else:
        # 只保留 schema 中定义的参数
        filtered_args = {}
        for key, value in args.items():
            if key in schema_properties:
                filtered_args[key] = value
            else:
                logger.debug("tool %s: filtering out unknown parameter: %s", tool.name, key)
    
    # 验证必填参数
    for field in required_fields:
        if field not in filtered_args or filtered_args[field] is None:
            # 对于 keyword 参数，尝试使用 product_keywords（优先使用 product_name）
            if field == "keyword" and product_keywords:
                # 优先使用 product_name（通常是第一个，因为 _extract_product_keywords_from_state 优先添加 product_name）
                keyword_value = product_keywords[0] if product_keywords else None
                if keyword_value:
                    filtered_args[field] = keyword_value
                    logger.info("tool %s: using product_keywords[0]='%s' for empty keyword (from intent analysis)", tool.name, filtered_args[field])
                else:
                    logger.warning("tool %s: required field 'keyword' is missing and no product_keywords available", tool.name)
            else:
                logger.warning("tool %s: required field '%s' is missing or None", tool.name, field)
        elif isinstance(filtered_args[field], str) and filtered_args[field].strip() == "":
            # 对于空字符串，如果是 keyword 且有 product_keywords，使用默认值
            if field == "keyword" and product_keywords:
                keyword_value = product_keywords[0] if product_keywords else None
                if keyword_value:
                    filtered_args[field] = keyword_value
                    logger.info("tool %s: replacing empty keyword with product_keywords[0]='%s' (from intent analysis)", tool.name, filtered_args[field])
                else:
                    logger.warning("tool %s: required field 'keyword' is empty string and no product_keywords available", tool.name)
            else:
                logger.warning("tool %s: required field '%s' is empty string", tool.name, field)
    
    return filtered_args


def _extract_product_keywords_from_state(state: GraphState) -> list:
    """从 state 中提取 product_keywords，用于工具调用的 keyword 参数
    
    注意：只提取与商品相关的实体信息（product_name, brand, features），
    不包含 user_preference（用户偏好），因为 user_preference 只用于回答参考，不用于工具调用。
    """
    intent_analysis = state.get("intent_analysis", {})
    entities = intent_analysis.get("entities", {}) if intent_analysis else {}
    product_keywords = []
    
    # 优先添加 product_name（最重要的关键词）
    if entities.get("product_name"):
        product_keywords.append(entities["product_name"])
    
    # 然后添加 brand
    if entities.get("brand"):
        product_keywords.append(entities["brand"])
    
    # 添加 features
    if entities.get("features"):
        features = entities["features"]
        if isinstance(features, list):
            product_keywords.extend(features)
        else:
            product_keywords.append(features)
    
    # 注意：user_preference 不添加到 product_keywords
    # user_preference 只用于回答参考，不用于工具调用的 keyword 参数
    
    return product_keywords


def _create_filtered_tool_node(tools: list[BaseTool], get_product_keywords: Callable[[GraphState], list] = None):
    """
    创建自定义 ToolNode 包装器，在调用工具之前过滤参数
    不修改 state["messages"] 中的原始 tool_call.args，保持 langgraph 上下文完整
    """
    # 创建工具名称到工具对象的映射
    tool_map = {tool.name: tool for tool in tools}
    
    async def _filtered_tool_node(state: GraphState) -> GraphState:
        """自定义工具节点，过滤参数后调用工具"""
        messages = state.get("messages", [])
        
        # 找到最后一个包含 tool_calls 的 AIMessage
        last_ai_message = None
        for msg in reversed(messages):
            if isinstance(msg, AIMessage) and hasattr(msg, "tool_calls") and msg.tool_calls:
                last_ai_message = msg
                break
        
        if not last_ai_message:
            logger.warning("filtered_tool_node: no AIMessage with tool_calls found")
            return state
        
        # 提取 product_keywords（如果可用）
        product_keywords = None
        if get_product_keywords:
            try:
                product_keywords = get_product_keywords(state)
                if product_keywords:
                    logger.info("filtered_tool_node: extracted product_keywords=%s from intent_analysis", product_keywords)
            except Exception as e:
                logger.warning("Failed to extract product_keywords: %s", e)
        
        # 处理每个 tool_call
        tool_messages = []
        for tool_call in last_ai_message.tool_calls:
            tool_name = getattr(tool_call, "name", None) or (tool_call.get("name") if isinstance(tool_call, dict) else None)
            if not tool_name:
                logger.warning("filtered_tool_node: tool_call missing name")
                continue
            
            # 查找对应的工具
            tool = tool_map.get(tool_name)
            if not tool:
                logger.warning("filtered_tool_node: tool '%s' not found in tool_map", tool_name)
                tool_call_id = getattr(tool_call, "id", None) or (tool_call.get("id") if isinstance(tool_call, dict) else "")
                tool_messages.append(ToolMessage(
                    content=f"Error: Tool '{tool_name}' not found",
                    tool_call_id=tool_call_id
                ))
                continue
            
            # 获取原始参数（不修改原始 tool_call）
            original_args = getattr(tool_call, "args", None) or (tool_call.get("args") if isinstance(tool_call, dict) else {})
            if not isinstance(original_args, dict):
                logger.warning("filtered_tool_node: tool '%s' args is not a dict: %s", tool_name, type(original_args))
                original_args = {}
            
            # 记录原始参数中的 keyword（用于调试）
            original_keyword = original_args.get("keyword", "")
            logger.info("filtered_tool_node: tool '%s' original keyword='%s' product_keywords=%s", tool_name, original_keyword, product_keywords)
            
            # 过滤参数
            filtered_args = _filter_tool_args(tool, original_args, product_keywords)
            
            # 记录过滤后的 keyword（用于调试）
            filtered_keyword = filtered_args.get("keyword", "")
            if original_keyword != filtered_keyword:
                logger.info("filtered_tool_node: tool '%s' keyword changed from '%s' to '%s'", tool_name, original_keyword, filtered_keyword)
            
            # 记录过滤信息
            removed_keys = set(original_args.keys()) - set(filtered_args.keys())
            if removed_keys:
                logger.info("filtered_tool_node: tool '%s' removed keys: %s", tool_name, removed_keys)
            
            # 调用工具（使用过滤后的参数）
            try:
                if hasattr(tool, "ainvoke"):
                    result = await tool.ainvoke(filtered_args)
                else:
                    result = tool.invoke(filtered_args)
                
                tool_call_id = getattr(tool_call, "id", None) or (tool_call.get("id") if isinstance(tool_call, dict) else "")
                tool_messages.append(ToolMessage(
                    content=str(result),
                    tool_call_id=tool_call_id
                ))
                logger.info("filtered_tool_node: tool '%s' invoked successfully with filtered args: %s", tool_name, list(filtered_args.keys()))
            except Exception as e:
                logger.error("filtered_tool_node: tool '%s' invocation failed: %s", tool_name, e, exc_info=True)
                tool_call_id = getattr(tool_call, "id", None) or (tool_call.get("id") if isinstance(tool_call, dict) else "")
                tool_messages.append(ToolMessage(
                    content=f"Error: {str(e)}",
                    tool_call_id=tool_call_id
                ))
        
        # 将工具消息添加到 state
        if tool_messages:
            state["messages"] = messages + tool_messages
        
        return state
    
    return _filtered_tool_node


def product_agent(llm, *, product_tools: list[BaseTool] | None = None):
    tools = product_tools or []
    llm_tools = llm.bind_tools(tools) if tools else llm

    async def _inner(state: GraphState) -> GraphState:
        msgs = state.get("prompt_messages") or state.get("messages", []) or []
        last_role = getattr(msgs[-1], "type", getattr(msgs[-1], "role", "")) if msgs else ""
        post_tool = last_role == "tool"
        user_msg = _latest_human_text(msgs)
        filtered_history = [m for m in msgs[:-1] if getattr(m, "type", getattr(m, "role", "")) != "tool"]
        history_block = _history_summary(filtered_history) if (state.get("memory_enabled") and filtered_history) else "(无历史)"
        tool_outputs = _recent_tool_results(msgs)
        tool_block = ""
        if tool_outputs and post_tool:
            tool_block = "\n最近工具返回：\n" + "\n".join(tool_outputs)
            # Check if there's an error about missing keyword
            tool_outputs_text = "\n".join(tool_outputs)
            if "keyword" in tool_outputs_text.lower() and "不能为空" in tool_outputs_text:
                tool_block += "\n**错误提示**：工具调用失败，原因是 keyword 参数为空。你必须重新调用工具，并确保 keyword 参数有值（从用户问题中提取的商品关键词）。"
        
        # Check memory content to determine if it contains specific product info or just preferences
        # Extract mem0 content from prompt_messages (mem0 messages are marked with [mem0] prefix)
        mem0_text = ""
        memory_has_products = False
        memory_preference_hint = ""
        prompt_msgs = state.get("prompt_messages", []) or []
        for msg in prompt_msgs:
            content = getattr(msg, "content", "") or ""
            role = getattr(msg, "type", getattr(msg, "role", "")) or ""
            # Check if this is a mem0 memory (long-term memory marked with [mem0])
            if role == "system" and "[mem0]" in content:
                # Extract the memory content (remove [mem0] prefix)
                if content.startswith("[mem0]"):
                    memory_content = content[6:].strip()
                elif content.startswith("[mem0] "):
                    memory_content = content[7:].strip()
                else:
                    idx = content.find("[mem0]")
                    memory_content = content[idx + 6:].strip()
                if memory_content:
                    mem0_text += " " + memory_content
        
        if mem0_text:
            mem0_text = mem0_text.strip()
            # Check if memory contains specific product names, IDs, or SKUs
            # If it only contains preferences like "用户喜欢拍照好的手机"，we need to query products
            if any(keyword in mem0_text.lower() for keyword in ["product_id", "sku", "商品id", "商品编号", "具体商品"]):
                memory_has_products = True
            elif any(keyword in mem0_text for keyword in ["喜欢", "偏好", "preference", "想要", "想买"]):
                memory_preference_hint = "\n注意：记忆中的信息主要是用户偏好，不包含具体商品信息。如果用户询问具体商品，请调用商品查询工具。"
        
        # Extract intent analysis for product keywords (用于工具调用)
        intent_analysis = state.get("intent_analysis", {})
        intent_summary = state.get("intent_summary", "")
        entities = intent_analysis.get("entities", {}) if intent_analysis else {}
        product_keywords = []
        if entities.get("product_name"):
            product_keywords.append(entities["product_name"])
        if entities.get("brand"):
            product_keywords.append(entities["brand"])
        if entities.get("features"):
            product_keywords.extend(entities["features"] if isinstance(entities["features"], list) else [entities["features"]])
        # 注意：user_preference 不添加到 product_keywords
        # user_preference 只用于回答参考，不用于工具调用的 keyword 参数
        
        tool_hint = ",".join([t.name for t in tools]) if tools else "(无商品工具已绑定)"
        logger.info(
            "product_agent start user=%s session=%s tools=%s memory=%s msg=%s intent_summary=%s product_keywords=%s",
            state.get("user_id"),
            state.get("session_id"),
            tool_hint,
            state.get("memory_enabled"),
            _preview(user_msg),
            intent_summary,
            product_keywords,
        )
        
        # Build enhanced prompt with memory guidance
        system_content = (
            "你是商品专家，基于结构化工具回答问题。\n\n"
            "## 工具调用规则（必须严格遵守）\n"
            "1. 有分类商品工具时优先使用对应分类（例如手机用 product_search_mobile），不要默认用通用 product_search\n"
            "2. **绝对要求**：调用任何商品搜索工具（product_search_*）时，keyword 参数是必填项，绝对不能为空、null 或空字符串。\n"
            "3. **重要**：必须优先使用意图分析中已提取的关键词作为 keyword 参数，不要自己重新提取。\n"
            "4. keyword 使用规则：\n"
            "   - **优先使用意图分析结果中的关键词**（见下方\"意图分析结果\"部分）\n"
            "   - 如果意图分析中提取了 product_name（如\"手机\"），必须使用它作为 keyword\n"
            "   - 如果意图分析中提取了 brand（如\"华为\"），可以结合 product_name 使用，或单独使用\n"
            "   - 如果用户问题模糊但意图分析中有 product_name，必须使用 product_name 作为 keyword\n"
            "   - 示例：\n"
            "     * 意图分析提取 product_name=\"手机\" → 必须调用 product_search_mobile(keyword=\"手机\")\n"
            "     * 意图分析提取 product_name=\"iPhone\" → 必须调用 product_search_mobile(keyword=\"iPhone\")\n"
            "     * 意图分析提取 product_name=\"手机\" + brand=\"华为\" → 可以调用 product_search_mobile(keyword=\"华为手机\" 或 \"手机\")\n"
            "5. 如果工具调用失败（如提示\"参数 keyword 不能为空\"），说明你没有正确提供 keyword，必须重新调用工具并确保 keyword 有值\n"
            "6. 工具参数精简且必须包含关键词/必填项；缺少信息先澄清，不要带空参数调用\n"
            "7. **非常重要**：当你已经成功调用过商品搜索工具并拿到结果时（系统会在提示中给出“最近工具返回”内容），必须直接基于这些结果生成最终回答，**不要再次调用任何商品搜索工具**，除非上一次工具结果明确为空或错误。\n"
            "8. 同一轮用户问题中，对同一类商品搜索工具（product_search_*）的调用次数最多一次；如果工具已经返回有效记录，就视为本轮工具调用已完成。\n"
            "9. 如无工具可用或调用失败，也要给出最接近的回答\n"
        )
        if not memory_has_products and memory_preference_hint:
            system_content += memory_preference_hint
        
        # 添加意图分析结果到系统提示词中
        if intent_analysis:
            system_content += "\n## 意图分析结果（必须参考）\n"
            if intent_summary:
                system_content += f"意图分析摘要：{intent_summary}\n"
            if entities:
                entity_parts = []
                if entities.get("product_name"):
                    entity_parts.append(f"商品名称：{entities['product_name']}")
                if entities.get("brand"):
                    entity_parts.append(f"品牌：{entities['brand']}")
                if entities.get("model"):
                    entity_parts.append(f"型号：{entities['model']}")
                if entities.get("price_range"):
                    entity_parts.append(f"价格区间：{entities['price_range']}")
                if entities.get("features"):
                    features = entities["features"]
                    if isinstance(features, list) and features:
                        entity_parts.append(f"特性：{', '.join(features)}")
                    elif features:
                        entity_parts.append(f"特性：{features}")
                if entity_parts:
                    system_content += "已提取的实体信息：" + " | ".join(entity_parts) + "\n"
                # 用户偏好单独展示，明确说明只用于回答参考，不用于工具调用
                if entities.get("user_preference"):
                    system_content += f"\n**用户偏好（仅用于回答参考，不用于工具调用）**：{entities['user_preference']}\n"
                    system_content += "注意：用户偏好信息只用于在回答时考虑用户喜好，不能作为工具调用的 keyword 参数。\n"
            if product_keywords:
                system_content += f"\n**可用关键词列表（用于工具调用）**：{', '.join(product_keywords)}\n"
                system_content += "**强制要求**：调用商品搜索工具时，必须从上述关键词列表中选择一个作为 keyword 参数，不能使用其他值或留空。\n"
                system_content += "注意：只有上述关键词列表中的值可以用于工具调用，用户偏好不能用于工具调用。\n"
        
        system_content += f"\n## 可用工具\n{tool_hint}\n"
        
        # Build human message with keyword hints
        human_content = f"用户问题：{user_msg}\n"
        human_content += f"历史对话：{history_block}{tool_block}\n"
        
        # 在 human message 中明确展示意图分析结果和关键词要求
        if intent_analysis and product_keywords:
            human_content += f"\n## 意图分析结果\n"
            if intent_summary:
                human_content += f"{intent_summary}\n"
            human_content += f"\n**已提取的关键词（用于工具调用）**：{', '.join(product_keywords)}\n"
            # 如果有用户偏好，单独说明其用途
            if entities.get("user_preference"):
                human_content += f"\n**用户偏好（仅用于回答参考）**：{entities['user_preference']}\n"
                human_content += "注意：用户偏好信息只用于在回答时考虑用户喜好，不能作为工具调用的 keyword 参数。\n"
            human_content += f"\n**强制要求**：\n"
            human_content += f"1. 调用商品搜索工具时，**必须**从上述关键词列表中选择一个作为 keyword 参数\n"
            human_content += f"2. 推荐使用 product_name（商品名称）作为 keyword，例如：keyword=\"{product_keywords[0]}\"\n"
            human_content += f"3. 绝对不能省略 keyword 参数，也不能设置为空字符串、null 或空值\n"
            human_content += f"4. 如果意图分析中提取了 product_name=\"{entities.get('product_name', '')}\"，必须使用它作为 keyword\n"
            human_content += f"5. **重要**：用户偏好不能用于工具调用，只能用于回答时参考用户喜好\n"
        elif product_keywords:
            human_content += f"\n**强制要求**：已从用户问题中提取到关键词：{', '.join(product_keywords)}。\n"
            human_content += f"调用商品搜索工具时，**必须**使用这些关键词之一作为 keyword 参数的值。例如：\n"
            human_content += f"- 如果调用 product_search_mobile，必须设置 keyword=\"{product_keywords[0]}\"\n"
            human_content += f"- 绝对不能省略 keyword 参数，也不能设置为空字符串\n"
        else:
            human_content += f"\n**强制要求**：调用商品搜索工具时，必须从用户问题\"{user_msg}\"中提取商品关键词作为 keyword 参数。\n"
            human_content += f"例如：如果用户提到\"手机\"，必须设置 keyword=\"手机\"；绝对不能省略或留空 keyword 参数。\n"
        
        human_content += "\n如需查询商品详情或检索，请调用相应的商品搜索工具。记住：keyword 参数是必填的，必须使用意图分析中提取的关键词，不能为空。"
        
        prompt = [
            SystemMessage(content=system_content),
            HumanMessage(content=human_content),
        ]
        
        # Get streaming queue for this trace_id if available
        trace_id = state.get("trace_id", "")
        stream_queue = _streaming_queue.get(trace_id) if trace_id else None

        # 使用 ainvoke 获取完整消息，避免 tool_calls 被分片
        logger.info(
            "product_agent: using ainvoke user=%s session=%s trace_id=%s prompt_length=%s",
            state.get("user_id"),
            state.get("session_id"),
            trace_id,
            sum(len(str(m.content)) for m in prompt),
        )

        full_content = ""
        tool_calls_detected = False

        try:
            accumulated_message: BaseMessage | None = await llm_tools.ainvoke(prompt)
        except Exception as e:
            logger.error(
                "product_agent: ainvoke error user=%s session=%s trace_id=%s error=%s",
                state.get("user_id"),
                state.get("session_id"),
                trace_id,
                str(e),
                exc_info=True,
            )
            raise

        if accumulated_message is not None:
            content = getattr(accumulated_message, "content", "") or ""
            tool_calls = getattr(accumulated_message, "tool_calls", None)
            tool_calls_detected = bool(tool_calls)

            if content:
                full_content = str(content)
                # 如果没有工具调用，则仍然通过 queue 向前端发送一次性内容
                if stream_queue and not tool_calls_detected:
                    try:
                        await stream_queue.put(
                            {
                                "type": "token",
                                "content": full_content,
                                "node": "product_agent",
                            }
                        )
                    except Exception as e:
                        logger.warning("Failed to send token to stream queue: %s", e)
        
        # Handle the result
        if tool_calls_detected and accumulated_message:
            # Has tool calls, clean up args and add to state for ToolNode routing
            tool_calls = getattr(accumulated_message, "tool_calls", None)
            if tool_calls:
                logger.info(
                    "product_agent: processing %d tool_calls user=%s session=%s",
                    len(tool_calls),
                    state.get("user_id"),
                    state.get("session_id")
                )
                stripped = False
                for tc in tool_calls:
                    args = getattr(tc, "args", None)
                    if args is None and isinstance(tc, dict):
                        args = tc.get("args")
                    if not isinstance(args, dict):
                        logger.warning(
                            "product_agent: tool_call has invalid args type: %s user=%s session=%s",
                            type(args),
                            state.get("user_id"),
                            state.get("session_id")
                        )
                        continue
                    
                    # Log tool call details for debugging
                    tool_name = getattr(tc, "name", None) or (tc.get("name") if isinstance(tc, dict) else "unknown")
                    logger.info(
                        "product_agent: tool_call name=%s args_keys=%s args=%s user=%s session=%s",
                        tool_name,
                        list(args.keys()) if args else "empty",
                        args if args else "empty",
                        state.get("user_id"),
                        state.get("session_id")
                    )
                    
                    # Check if args is empty (this is the problem)
                    if not args or len(args) == 0:
                        logger.warning(
                            "product_agent: tool_call %s has empty args! This will cause tool invocation to fail. user=%s session=%s",
                            tool_name,
                            state.get("user_id"),
                            state.get("session_id")
                        )
                    
                    # Clean up noisy keys only (don't remove valid tool parameters)
                    for noisy_key in ["records", "history", "messages", "runtime", "runtime_config"]:
                        if noisy_key in args:
                            args.pop(noisy_key, None)
                            stripped = True
                    
                    if hasattr(tc, "args"):
                        tc.args = args
                    elif isinstance(tc, dict):
                        tc["args"] = args
                
                if stripped:
                    logger.info(
                        "product_agent stripped noisy keys from tool args user=%s session=%s",
                        state.get("user_id"),
                        state.get("session_id")
                    )
            state["messages"].append(accumulated_message)
            logger.info(
                "product_agent: added AIMessage with tool_calls to state user=%s session=%s",
                state.get("user_id"),
                state.get("session_id")
            )
        elif accumulated_message:
            # No tool calls - final response
            if not full_content and hasattr(accumulated_message, "content"):
                full_content = accumulated_message.content or ""
            if full_content:
                final_msg = AIMessage(content=full_content)
                state["messages"].append(final_msg)
                logger.info(
                    "product_agent: added final response message user=%s session=%s content_length=%s",
                    state.get("user_id"),
                    state.get("session_id"),
                    len(full_content)
                )
            else:
                state["messages"].append(accumulated_message)
                logger.info(
                    "product_agent: added accumulated message (no content) user=%s session=%s",
                    state.get("user_id"),
                    state.get("session_id")
                )
        else:
            # Fallback: create message from content
            logger.error(
                "product_agent: no accumulated_message and no tool_calls detected! user=%s session=%s full_content_length=%s",
                state.get("user_id"),
                state.get("session_id"),
                len(full_content)
            )
            if full_content:
                state["messages"].append(AIMessage(content=full_content))
                logger.info(
                    "product_agent: fallback - added message from full_content user=%s session=%s",
                    state.get("user_id"),
                    state.get("session_id")
                )
            else:
                state["messages"].append(AIMessage(content=""))
                logger.warning(
                    "product_agent: fallback - added empty message user=%s session=%s",
                    state.get("user_id"),
                    state.get("session_id")
                )
        
        return state

    return _inner


def order_agent(llm, *, order_tools: list[BaseTool] | None = None):
    tools = order_tools or []
    llm_tools = llm.bind_tools(tools) if tools else llm

    async def _inner(state: GraphState) -> GraphState:
        msgs = state.get("prompt_messages") or state.get("messages", []) or []
        last_role = getattr(msgs[-1], "type", getattr(msgs[-1], "role", "")) if msgs else ""
        post_tool = last_role == "tool"
        user_msg = _latest_human_text(msgs)
        filtered_history = [m for m in msgs[:-1] if getattr(m, "type", getattr(m, "role", "")) != "tool"]
        history_block = _history_summary(filtered_history) if (state.get("memory_enabled") and filtered_history) else "(无历史)"
        tool_outputs = _recent_tool_results(msgs)
        tool_block = ""
        if tool_outputs and post_tool:
            tool_block = "\n最近工具返回：\n" + "\n".join(tool_outputs)
        runtime_cfg = state.get("runtime_config", {})
        order_id = runtime_cfg.get("order_id")
        user_id = state.get("user_id")
        tool_hint = ",".join([t.name for t in tools]) if tools else "(无订单工具已绑定)"
        logger.info(
            "order_agent start user=%s session=%s order_id=%s tools=%s memory=%s msg=%s",
            user_id,
            state.get("session_id"),
            order_id,
            tool_hint,
            state.get("memory_enabled"),
            _preview(user_msg),
        )
        prompt = [
            SystemMessage(
                content=(
                    "你是订单支持专员，基于结构化工具解释订单状态并给出下一步建议。\n"
                    "- 有订单工具时优先调用工具；查询用户历史订单可使用 userId + status=0 + page=1 + pageSize=10\n"
                    "- 若仅询问历史购买/订单列表，使用订单查询类工具而非单条订单状态\n"
                    "- 若已经拿到工具返回，请直接基于返回内容回答，除非缺少信息再考虑调用新工具\n"
                    "- 调用工具时只填写必要字段，不要把完整对话/records/历史传给工具；工具参数保持精简\n"
                    "- 如无工具可用或调用失败，也要给出最接近的回答\n"
                    "- 调用工具时必须传 userId={user_id}；如需单条订单状态才要求 order_id\n"
                    f"- 可用工具: {tool_hint}\n"
                    f"- order_id(如提供): {order_id or '(未提供)'}"
                )
            ),
            HumanMessage(
                content=(
                    f"用户问题：{user_msg}\n"
                    f"历史对话：{history_block}{tool_block}\n"
                )
            ),
        ]
        
        # Get streaming queue for this trace_id if available
        trace_id = state.get("trace_id", "")
        stream_queue = _streaming_queue.get(trace_id) if trace_id else None
        
        # 使用 ainvoke 获取完整响应，避免 tool_calls 被分片
        full_content = ""
        accumulated_message: BaseMessage | None = None
        tool_calls_detected = False

        try:
            accumulated_message = await llm_tools.ainvoke(prompt)
        except Exception as e:
            logger.error(
                "order_agent: ainvoke error user=%s session=%s trace_id=%s error=%s",
                user_id,
                state.get("session_id"),
                trace_id,
                str(e),
                exc_info=True,
            )
            raise

        if accumulated_message is not None:
            content = getattr(accumulated_message, "content", "") or ""
            if content:
                full_content = str(content)
                # 无工具调用时，仍然可以把文本通过 queue 发送给前端
                if stream_queue:
                    try:
                        await stream_queue.put(
                            {
                                "type": "token",
                                "content": full_content,
                                "node": "order_agent",
                            }
                        )
                    except Exception as e:
                        logger.warning("Failed to send token to stream queue: %s", e)

            chunk_tool_calls = getattr(accumulated_message, "tool_calls", None)
            tool_calls_detected = bool(chunk_tool_calls)

        # Handle the result
        if tool_calls_detected and accumulated_message:
            # Has tool calls, patch userId and clean up args, then add to state for ToolNode routing
            tool_calls = getattr(accumulated_message, "tool_calls", None)
            if tool_calls:
                patched = False
                for tc in tool_calls:
                    args = getattr(tc, "args", None)
                    if args is None and isinstance(tc, dict):
                        args = tc.get("args")
                    if not isinstance(args, dict):
                        continue
                    current_uid = args.get("userId")
                    if current_uid in (None, "", "user_id") or current_uid != user_id:
                        args["userId"] = user_id
                        if hasattr(tc, "args"):
                            tc.args = args
                        elif isinstance(tc, dict):
                            tc["args"] = args
                        patched = True
                    for noisy_key in ["records", "history", "messages", "runtime", "runtime_config"]:
                        if noisy_key in args:
                            args.pop(noisy_key, None)
                            patched = True
                if patched:
                    logger.info("order_agent patched tool_calls userId=%s", user_id)
            state["messages"].append(accumulated_message)
        elif accumulated_message:
            # No tool calls - final response
            if not full_content and hasattr(accumulated_message, "content"):
                full_content = accumulated_message.content or ""
            if full_content:
                final_msg = AIMessage(content=full_content)
                state["messages"].append(final_msg)
            else:
                state["messages"].append(accumulated_message)
        else:
            # Fallback: create message from content
            if full_content:
                state["messages"].append(AIMessage(content=full_content))
            else:
                state["messages"].append(AIMessage(content=""))
        
        return state

    return _inner


def clarify_node(state: GraphState) -> GraphState:
    user_msg = state["messages"][-1].content if state["messages"] else ""
    reply = (
        "你好！我可以帮你解答商品或订单相关的问题。\n"
        "- 输入 1 或“商品”继续商品咨询\n"
        "- 输入 2 或“订单”继续订单/售后/物流\n"
        f"你刚才的提问：{user_msg}"
    )
    logger.info("clarify_node reply=%s", reply)
    state["messages"].append(AIMessage(content=reply))
    return state


def _build_graph(
    llm,
    *,
    product_tools: list[BaseTool] | None = None,
    order_tools: list[BaseTool] | None = None,
    memory_recall=None,
    memory_write=None,
    checkpointer=None,
):
    builder = StateGraph(GraphState)
    # 添加意图识别节点（在路由之前）
    builder.add_node("intent_analysis", intent_analysis_node(llm))
    builder.add_node("router", router_node(llm))
    if memory_recall:
        builder.add_node("memory_recall", memory_recall)
    if memory_write:
        builder.add_node("memory_write", memory_write)

    builder.add_node("product_agent", product_agent(llm, product_tools=product_tools))
    if product_tools:
        # 使用自定义的过滤 ToolNode，传递获取 product_keywords 的函数
        filtered_product_tool_node = _create_filtered_tool_node(
            product_tools,
            get_product_keywords=_extract_product_keywords_from_state
        )
        builder.add_node("product_tools", filtered_product_tool_node)

    builder.add_node("order_agent", order_agent(llm, order_tools=order_tools))
    if order_tools:
        # 对于订单工具，也使用过滤节点（虽然可能不需要 product_keywords）
        filtered_order_tool_node = _create_filtered_tool_node(order_tools)
        builder.add_node("order_tools", filtered_order_tool_node)

    builder.add_node("clarify", clarify_node)

    # 新的流程：memory_recall -> intent_analysis -> router -> (product_agent/order_agent/clarify)
    if memory_recall:
        builder.set_entry_point("memory_recall")
        builder.add_edge("memory_recall", "intent_analysis")
    else:
        builder.set_entry_point("intent_analysis")
    
    # intent_analysis 完成后进入 router
    builder.add_edge("intent_analysis", "router")

    builder.add_conditional_edges(
        "router",
        _route_selector,
        {
            "product": "product_agent",
            "order": "order_agent",
            "clarify": "clarify",
        },
    )

    if product_tools:
        builder.add_conditional_edges(
            "product_agent",
            tools_condition,
            {
                "tools": "product_tools",
                "__end__": "memory_write" if memory_write else END,
            },
        )
        builder.add_edge("product_tools", "product_agent")
    else:
        builder.add_edge("product_agent", "memory_write" if memory_write else END)

    if order_tools:
        builder.add_conditional_edges(
            "order_agent",
            tools_condition,
            {
                "tools": "order_tools",
                "__end__": "memory_write" if memory_write else END,
            },
        )
        builder.add_edge("order_tools", "order_agent")
    else:
        builder.add_edge("order_agent", "memory_write" if memory_write else END)

    builder.add_edge("clarify", "memory_write" if memory_write else END)

    if memory_write:
        builder.add_edge("memory_write", END)

    # Compile graph with reduced recursion limit to prevent excessive retries
    # Default recursion limit is 25, reducing to 2 for better debugging
    # This limits the number of times the graph can loop (e.g., agent -> tools -> agent)
    compiled = builder.compile(checkpointer=checkpointer)
    
    # Note: recursion_limit is set via config when invoking the graph, not here
    # We'll set it in the invoke/astream calls via config parameter
    return compiled


def build_graph_memory(
    llm,
    *,
    product_tools: list[BaseTool] | None = None,
    order_tools: list[BaseTool] | None = None,
    memory_recall=None,
    memory_write=None,
    checkpointer=None,
):
    return _build_graph(
        llm,
        product_tools=product_tools,
        order_tools=order_tools,
        memory_recall=memory_recall,
        memory_write=memory_write,
        checkpointer=checkpointer,
    )


def build_graph_stateless(
    llm,
    *,
    product_tools: list[BaseTool] | None = None,
    order_tools: list[BaseTool] | None = None,
):
    return _build_graph(
        llm,
        product_tools=product_tools,
        order_tools=order_tools,
        memory_recall=None,
        memory_write=None,
        checkpointer=None,
    )


async def run_once_memory(
    graph,
    user_id: str,
    session_id: str,
    message: str,
    *,
    agent_id: str,
    trace_id: str,
    runtime_config: dict | None = None,
    callbacks: list | None = None,
    history: list[BaseMessage] | None = None,
) -> dict:
    """Invoke graph with checkpoint-backed memory."""
    runtime_config = runtime_config or {}
    logger.info(
        "run_once_memory start user=%s session=%s agent=%s trace=%s callbacks=%s",
        user_id,
        session_id,
        agent_id,
        trace_id,
        bool(callbacks),
    )
    config_base = {
        "configurable": {
            "thread_id": f"{agent_id}:{session_id}",
        }
    }

    initial_messages: list[BaseMessage] = []
    try:
        if hasattr(graph, "aget_state"):
            snapshot = await graph.aget_state(config_base)
        else:
            snapshot = graph.get_state(config_base)
        if snapshot and getattr(snapshot, "values", None):
            initial_messages = list(snapshot.values.get("messages", []) or [])
    except Exception:
        logger.warning("load checkpoint history failed user=%s session=%s", user_id, session_id, exc_info=True)

    if not initial_messages and history:
        initial_messages = list(history)

    initial_messages.append(HumanMessage(content=message))
    state: GraphState = {
        "messages": initial_messages,
        "route": "clarify",
        "user_id": user_id,
        "session_id": session_id,
        "agent_id": agent_id,
        "memory_enabled": True,
        "trace_id": trace_id,
        "runtime_config": runtime_config,
    }
    return await _invoke_and_format(
        graph,
        state,
        user_id=user_id,
        session_id=session_id,
        agent_id=agent_id,
        memory_enabled=True,
        trace_id=trace_id,
        callbacks=callbacks,
        config_override=config_base,
    )


async def run_once_stateless(
    graph,
    user_id: str,
    session_id: str,
    message: str,
    *,
    agent_id: str,
    trace_id: str,
    runtime_config: dict | None = None,
    callbacks: list | None = None,
    history: list[BaseMessage] | None = None,
) -> dict:
    """Invoke graph without checkpoint-backed memory."""
    runtime_config = runtime_config or {}
    logger.info(
        "run_once_stateless start user=%s session=%s agent=%s trace=%s callbacks=%s",
        user_id,
        session_id,
        agent_id,
        trace_id,
        bool(callbacks),
    )
    initial_messages: list[BaseMessage] = list(history or [])
    initial_messages.append(HumanMessage(content=message))
    state: GraphState = {
        "messages": initial_messages,
        "route": "clarify",
        "user_id": user_id,
        "session_id": session_id,
        "agent_id": agent_id,
        "memory_enabled": False,
        "trace_id": trace_id,
        "runtime_config": runtime_config,
    }
    return await _invoke_and_format(
        graph,
        state,
        user_id=user_id,
        session_id=session_id,
        agent_id=agent_id,
        memory_enabled=False,
        trace_id=trace_id,
        callbacks=callbacks,
        config_override=None,
    )


async def run_once_memory_stream(
    graph,
    user_id: str,
    session_id: str,
    message: str,
    *,
    agent_id: str,
    trace_id: str,
    runtime_config: dict | None = None,
    callbacks: list | None = None,
    history: list[BaseMessage] | None = None,
):
    """Stream graph execution with checkpoint-backed memory."""
    runtime_config = runtime_config or {}
    logger.info(
        "run_once_memory_stream start user=%s session=%s agent=%s trace=%s callbacks=%s",
        user_id,
        session_id,
        agent_id,
        trace_id,
        bool(callbacks),
    )
    config_base = {
        "configurable": {
            "thread_id": f"{agent_id}:{session_id}",
        }
    }

    initial_messages: list[BaseMessage] = []
    try:
        if hasattr(graph, "aget_state"):
            snapshot = await graph.aget_state(config_base)
        else:
            snapshot = graph.get_state(config_base)
        if snapshot and getattr(snapshot, "values", None):
            initial_messages = list(snapshot.values.get("messages", []) or [])
    except Exception:
        logger.warning("load checkpoint history failed user=%s session=%s", user_id, session_id, exc_info=True)

    if not initial_messages and history:
        initial_messages = list(history)

    initial_messages.append(HumanMessage(content=message))
    state: GraphState = {
        "messages": initial_messages,
        "route": "clarify",
        "user_id": user_id,
        "session_id": session_id,
        "agent_id": agent_id,
        "memory_enabled": True,
        "trace_id": trace_id,
        "runtime_config": runtime_config,
    }
    async for event in _astream_events_and_format(
        graph,
        state,
        user_id=user_id,
        session_id=session_id,
        agent_id=agent_id,
        memory_enabled=True,
        trace_id=trace_id,
        callbacks=callbacks,
        config_override=config_base,
    ):
        yield event


async def run_once_stateless_stream(
    graph,
    user_id: str,
    session_id: str,
    message: str,
    *,
    agent_id: str,
    trace_id: str,
    runtime_config: dict | None = None,
    callbacks: list | None = None,
    history: list[BaseMessage] | None = None,
):
    """Stream graph execution without checkpoint-backed memory."""
    runtime_config = runtime_config or {}
    logger.info(
        "run_once_stateless_stream start user=%s session=%s agent=%s trace=%s callbacks=%s",
        user_id,
        session_id,
        agent_id,
        trace_id,
        bool(callbacks),
    )
    initial_messages: list[BaseMessage] = list(history or [])
    initial_messages.append(HumanMessage(content=message))
    state: GraphState = {
        "messages": initial_messages,
        "route": "clarify",
        "user_id": user_id,
        "session_id": session_id,
        "agent_id": agent_id,
        "memory_enabled": False,
        "trace_id": trace_id,
        "runtime_config": runtime_config,
    }
    async for event in _astream_events_and_format(
        graph,
        state,
        user_id=user_id,
        session_id=session_id,
        agent_id=agent_id,
        memory_enabled=False,
        trace_id=trace_id,
        callbacks=callbacks,
        config_override=None,
    ):
        yield event


async def _invoke_and_format(
    graph,
    state: GraphState,
    *,
    user_id: str,
    session_id: str,
    agent_id: str,
    memory_enabled: bool,
    trace_id: str,
    callbacks: list | None = None,
    config_override: dict | None = None,
) -> dict:
    cfg = {
        "metadata": {
            "userId": user_id,
            "sessionId": session_id,
            "agentId": agent_id,
            "memoryEnabled": memory_enabled,
            "traceId": trace_id,
        },
        "run_name": "agent-flow-run",
        "callbacks": callbacks or [],
    }
    if config_override:
        cfg.update(config_override)

    result = await graph.ainvoke(state, config=cfg)
    messages = result.get("messages", [])
    route = result.get("route", "clarify")
    route_reason = result.get("route_reason")
    if messages:
        content = messages[-1].content
        if not str(content).strip():
            content = "你好！我可以帮助解答商品或订单相关问题，请告诉我是商品还是订单。"
        logger.info("run_once end route=%s reply=%s", route, content)
        return {
            "content": content if content else "(空响应)",
            "route": route,
            "route_reason": route_reason,
            "messages": messages,
        }
    logger.info("run_once end with no messages")
    return {"content": "(空响应)", "route": route, "route_reason": route_reason, "messages": messages}


async def _astream_events_and_format(
    graph,
    state: GraphState,
    *,
    user_id: str,
    session_id: str,
    agent_id: str,
    memory_enabled: bool,
    trace_id: str,
    callbacks: list | None = None,
    config_override: dict | None = None,
):
    """Stream graph execution events and yield LLM tokens in real-time."""
    cfg = {
        "metadata": {
            "userId": user_id,
            "sessionId": session_id,
            "agentId": agent_id,
            "memoryEnabled": memory_enabled,
            "traceId": trace_id,
        },
        "run_name": "agent-flow-run",
        "callbacks": callbacks or [],
    }
    if config_override:
        cfg.update(config_override)

    route = "clarify"
    route_reason = None
    full_content = ""
    messages = []

    # Create streaming queue for this trace_id
    stream_queue = asyncio.Queue()
    _streaming_queue[trace_id] = stream_queue

    try:
        # 使用 LangGraph 的 astream，并开启 stream_mode="updates" 获取节点级别的完整状态
        async for event in graph.astream(state, config=cfg, stream_mode="updates"):
            # event 通常是 dict，包含当前图状态/节点输出
            if isinstance(event, dict):
                # 更新最新的 route / route_reason / messages，便于最后汇总
                if "route" in event:
                    route = event.get("route", route)
                if "route_reason" in event:
                    route_reason = event.get("route_reason", route_reason)
                if "messages" in event:
                    messages = event.get("messages", messages) or messages

            # 将节点内部通过 _streaming_queue 推送的 token 取出并向外转发
            while True:
                try:
                    item = await asyncio.wait_for(stream_queue.get(), timeout=0.01)
                except asyncio.TimeoutError:
                    break

                if isinstance(item, dict) and item.get("type") == "error":
                    # 直接向上游抛出错误事件
                    yield item
                    break

                if isinstance(item, dict) and item.get("type") == "token":
                    token_content = item.get("content", "")
                    node_name = item.get("node", "clarify")
                    if token_content:
                        full_content += token_content
                        yield {
                            "type": "token",
                            "content": token_content,
                            "node": node_name,
                            "route": route,
                            "route_reason": route_reason,
                        }

        # 图执行结束：如果没有流过内容，则从最终消息中拆分为 token 以兼容前端
        if messages and not full_content:
            last_msg = messages[-1]
            if isinstance(last_msg, BaseMessage):
                content = getattr(last_msg, "content", "") or ""
                if content:
                    chunks: list[str] = []
                    lines = content.split("\n")
                    for i, line in enumerate(lines):
                        if line.strip():
                            chunks.append(line + ("\n" if i < len(lines) - 1 else ""))
                        elif i < len(lines) - 1:
                            chunks.append("\n")
                    if not chunks:
                        words = content.split()
                        for word in words:
                            chunks.append(word + " ")
                    for chunk in chunks:
                        full_content += chunk
                        yield {
                            "type": "token",
                            "content": chunk,
                            "node": "clarify",
                            "route": route,
                            "route_reason": route_reason,
                        }

        if not full_content.strip():
            full_content = "你好！我可以帮助解答商品或订单相关问题，请告诉我是商品还是订单。"

        # 最终一次性返回完整结果
        yield {
            "type": "done",
            "content": full_content,
            "route": route,
            "route_reason": route_reason,
            "messages": messages,
        }

    except Exception as e:
        logger.exception("Error in astream_events: %s", e)
        # Clean up on error
        if trace_id in _streaming_queue:
            del _streaming_queue[trace_id]
        raise

    finally:
        # 正常完成后也要确保清理 streaming queue
        if trace_id in _streaming_queue:
            del _streaming_queue[trace_id]
