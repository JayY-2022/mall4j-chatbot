## 1. 规范
- [x] 草拟 proposal（Memory/NoMemory 双图、memory node 差异、短期/长期记忆职责）
- [x] 设计说明：Memory Agent 内 memory node 不再判断 `memory_mode`，短期 PG（10 轮）+ mem0 召回/写入、降级策略
- [x] 编写/更新 `specs/memory-agent/spec.md`（双图路由、短期 10 轮、mem0 召回/写入、memory node 形态、userId 注入、tracing 元数据）
- [x] `openspec validate add-memory-agent-usage --strict`

## 2. 实现（待后续阶段）
- [x] 入口 API 路由：根据 `memory_mode` 调用 Memory Agent 或 NoMemory Agent；state/tracing 写入 camelCase 元数据
- [x] Memory Agent 短期记忆节点：PG 读取最近 10 轮（旧→新）、截断最旧；写回失败仅警告
- [x] Memory Agent 长期记忆节点：mem0 检索 + 选择性写入（高价值内容），失败仅警告不阻塞（当前为占位实现）
- [x] 召回/写回合并节点：先召回短+长（超长先丢长期再裁短期最旧），出节点后写回短期必写、长期可选写
- [x] 提示与工具：提示使用 state.userId，工具调用一致；保持与存储/检索的 ID 对齐
- [x] 观测与降级：Langfuse 等 tracing 含 userId/sessionId/agentId/traceId/memoryMode，记忆故障降级为无记忆但不中断回复

## 3. 验证
- [ ] 单元/集成验证：Memory/NoMemory 路由、短期截断 10 轮、mem0 检索失败降级、mem0 写入失败不中断
- [ ] 端到端自测：不同 `memory_mode`、有无长期写入、工具调用包含 userId、一致的 tracing 元数据
- [ ] 更新任务状态
