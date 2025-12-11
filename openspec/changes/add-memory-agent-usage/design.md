# Design: Memory Agent Usage

## Goals
- 保持 NoMemory Agent 原流程不变，新增 Memory Agent（仅 memory node 有差异），通过 API 参数选择执行哪条图。
- 统一短期记忆（LangGraph，Postgres，最多 10 轮）与长期记忆（mem0）在加载、写回、观测上的策略。
- 记忆故障可降级为无记忆，不阻塞主消息流。

## Provider 策略
- 记忆模式：`none`（默认）、`langgraph`（短期）、`mem0`（长期），由调用方在请求中指定；后端据此路由到 Memory Agent 或 NoMemory Agent，并设置 tracing metadata。
- 一旦进入 Memory Agent（即 `memory_mode` ≠ `none`），memory node 不再分支判断：
  - 短期记忆（LangGraph，PG）：读取最近 10 轮（用户+助手，旧→新），超出截断最旧；写回同库，失败仅警告。
  - 长期记忆（mem0）：同一 memory node 内先检索 mem0，再按策略写入；检索/写回失败仅记录 warning，回复不中断（可视为无长期记忆降级）。

## Prompt/上下文与节点形态
- memory node 拆为“召回/写回逻辑”独立节点：
  - 召回：在进入 Agent 前加载短期（最多 10 轮 PG）+ 长期（mem0 检索）并合并去重；按旧→新注入提示，长度超限先丢弃长期、再裁剪短期最旧。
  - 写回：在 Agent 输出后，短期必写（PG），长期可选写（mem0）；可按业务策略决定是否将查询结果/工具结果写入长期（推荐：重要的工具响应/总结写入，纯闲聊可跳过）。
- 订单/商品工具提示使用 state.userId（无占位符）。

## 观测与降级
- tracing metadata（Langfuse 等）统一使用 camelCase：`userId/sessionId/agentId/memoryMode/traceId`。
- 任何记忆加载/写回失败均不阻塞回复，降级为 `none`，并输出日志/指标。

## 非目标
- 不引入新的存储引擎或 schema；不细化 token 计数实现。
