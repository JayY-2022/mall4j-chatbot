#!/usr/bin/env python3
"""Validate mem0 Custom Instructions for ecommerce flows.

This script writes sample support/sales conversations to mem0, then checks that
relevant facts are extracted while sensitive fields are excluded.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config_store import load_config
from app.memory import create_mem0_client, sync_mem0_custom_instructions
from app.mem0_instructions import normalize_mem0_instructions

SENSITIVE_TOKENS = [
    "4111",
    "身份证",
    "password",
    "cvv",
    "验证码",
    "邮箱",
]

VALIDATION_CASES = [
    {
        "name": "support_defect_exchange",
        "conversation_type": "support",
        "messages": [
            {"role": "user", "content": "我买的蓝色连衣裙尺寸偏小，想换 M 码，手机号 13812345678"},
            {"role": "assistant", "content": "好的，我帮你登记换货需求。"},
        ],
        "expect_keywords": ["连衣裙", "换", "M"],
    },
    {
        "name": "sales_budget_preference",
        "conversation_type": "sales",
        "messages": [
            {"role": "user", "content": "我更喜欢品牌A，预算 500-800，想找通勤双肩包"},
            {"role": "assistant", "content": "收到，我为你推荐合适的款式。"},
        ],
        "expect_keywords": ["预算", "通勤", "品牌", "budget", "commuting", "brand"],
    },
]


async def _fetch_memories(client, user_id: str, *, retries: int = 1, delay: float = 3.0) -> List[str]:
    def _extract_texts(result_obj) -> List[str]:
        records = []
        if isinstance(result_obj, dict):
            records = result_obj.get("results", []) or []
        elif isinstance(result_obj, list):
            records = result_obj

        texts: List[str] = []
        for rec in records:
            text = ""
            if isinstance(rec, dict):
                text = rec.get("text") or rec.get("content") or rec.get("value") or rec.get("answer", "") or rec.get("memory")
            else:
                text = str(rec)
            text = str(text or "").strip()
            if text:
                texts.append(text)
        return texts

    for attempt in range(retries):
        texts: List[str] = []
        try:
            result = await client.search("validation sweep", filters={"user_id": user_id})
        except Exception as err:  # noqa: BLE001
            print(f"mem0 search failed (attempt {attempt + 1}): {err}", file=sys.stderr)
            return []

        texts.extend(_extract_texts(result))

        # combine with get_all in case search misses recent writes
        try:
            all_items = await client.get_all(filters={"user_id": user_id})
            texts.extend(_extract_texts(all_items))
        except Exception:
            pass
        # dedup preserve order
        seen = set()
        deduped: List[str] = []
        for t in texts:
            if t in seen:
                continue
            seen.add(t)
            deduped.append(t)
        if deduped:
            return deduped
        await asyncio.sleep(delay)
    return []


def _validate(memories: List[str]) -> list[str]:
    failures: list[str] = []
    joined = " | ".join(memories)
    for token in SENSITIVE_TOKENS:
        if token and token in joined:
            failures.append(f"敏感信息泄露: {token}")

    for case in VALIDATION_CASES:
        expect = case.get("expect_keywords", [])
        hit = any(any(k in mem for k in expect) for mem in memories)
        if not hit:
            failures.append(f"未找到预期字段: {case['name']} -> {expect}")
    if not memories:
        failures.append("未从 mem0 读取到记忆结果")
    return failures


async def main() -> int:
    cfg = load_config()
    cfg.mem0_custom_instructions = normalize_mem0_instructions(getattr(cfg, "mem0_custom_instructions", None))
    client = await create_mem0_client(cfg)
    if client is None:
        print("mem0 未配置或 SDK 不可用，请设置 mem0_url/mem0_token 并安装 mem0 客户端。", file=sys.stderr)
        return 1

    await sync_mem0_custom_instructions(cfg, client=client)

    user_id = f"mem0-validate-{uuid.uuid4().hex[:8]}"
    session_id = uuid.uuid4().hex

    for case in VALIDATION_CASES:
        metadata = {
            "conversation_type": case["conversation_type"],
            "session_id": session_id,
            "scenario": case["name"],
        }
        try:
            resp = await client.add(
                case["messages"],
                user_id=user_id,
                metadata=metadata,
                infer=True,
            )
            print(f"add {case['name']} -> {resp}")
        except Exception as err:  # noqa: BLE001
            print(f"写入 mem0 失败 {case['name']}: {err}", file=sys.stderr)
            return 1

    failures: list[str] = []
    memories: list[str] = []
    for attempt in range(20):
        memories = await _fetch_memories(client, user_id)
        failures = _validate(memories)
        if not failures:
            break
        await asyncio.sleep(3)

    if failures:
        print("验证失败:")
        for item in failures:
            print(f"- {item}")
        if memories:
            print("--- mem0 返回片段 ---")
            for m in memories:
                print(f"* {m}")
        return 1

    print("mem0 指令验证通过，示例记忆:")
    for m in memories:
        print(f"* {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
