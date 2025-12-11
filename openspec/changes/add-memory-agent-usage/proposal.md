# Change: 定义 Memory Agent 使用规范

## Why
- 目前 NoMemory Agent 已跑通，但缺少对启用记忆时的统一约束，导致前后端如何选择 provider、加载/写回历史、以及故障兜底不明确。
- LangGraph 与 mem0 两种记忆模式并存，需要规范化调用和观测字段，避免提示词注入记忆时出现差异或数据丢失。

## What Changes
- 新增 “memory-agent” 能力需求，明确：
  - Memory Agent 与 NoMemory Agent 是两条平行的图，只在 memory node 上分叉；API 通过 memory 参数选择调用哪条图。
  - 短期记忆（LangGraph memory）：使用 Postgres，最多保留最近 10 轮，对应 memory node 的读取/写回规则与截断策略。
  - 长期记忆（mem0）：用作长期存储，说明召回/写入的节点设计与异常降级；分析检索结果是否写入记忆。
  - 观测：Langfuse 等 tracing 中的 memoryMode/user/session 元数据保持一致。
- 在设计中讨论：短期 vs 长期记忆的使用策略、召回/写回是否独立节点、哪些响应要落入记忆。
- 列出实施任务与校验步骤。

## Impact
- 受影响规范：新增 `memory-agent` 能力（不修改其他能力）。
- 受影响代码：后端/前端在实现阶段需遵循新的记忆模式选择、上下文加载、写回与追踪要求。
