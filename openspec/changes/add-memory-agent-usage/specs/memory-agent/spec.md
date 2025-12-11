## ADDED Requirements

### Requirement: Memory 与 NoMemory 双 Agent 选择
系统必须（MUST）同时存在 Memory Agent 与 NoMemory Agent，两者流程一致，仅在 memory node 上差异；入口 API 通过 `memory_mode` 选择调用哪张图。

#### Scenario: 按 memory_mode 路由到 Memory Agent
- **GIVEN** 请求携带 `memory_mode=langgraph` 或 `mem0`
- **WHEN** 后端选择执行图
- **THEN** 调用 Memory Agent（包含 memory node），并在 state/tracing 中设置 `memoryMode` 与 `userId`、`sessionId`。

#### Scenario: 默认走 NoMemory Agent
- **GIVEN** 请求未携带 `memory_mode`
- **WHEN** 后端选择执行图
- **THEN** 调用 NoMemory Agent（无 memory node），并将 `memoryMode=none` 写入元数据。

### Requirement: 短期记忆（LangGraph，Postgres，仅 10 轮）
一旦进入 Memory Agent，memory node 必须（MUST）执行短期记忆：使用 Postgres 读取最近 10 轮历史（用户+助手，旧→新），超出部分截断最旧；写回同库，失败仅记录 warning，不阻塞响应。

#### Scenario: 短期记忆读取与截断
- **GIVEN** 已路由到 Memory Agent，历史超过 10 轮
- **WHEN** memory node 加载上下文
- **THEN** 仅取最近 10 轮（旧→新）注入提示，最旧的被丢弃。

#### Scenario: 短期写回失败不阻塞
- **GIVEN** 已路由到 Memory Agent 且已生成回复
- **WHEN** 写回 Postgres 失败
- **THEN** 继续返回回复并记录 warning，不重试阻塞主流程。

### Requirement: 长期记忆（mem0）召回与写入
Memory Agent 的 memory node 必须（MUST）先尝试从 mem0 检索长期记忆片段，再按策略写回；检索/写回失败应（SHALL）仅记录 warning，回复不中断（可视为无长期记忆降级）。

#### Scenario: mem0 召回失败时降级
- **GIVEN** 已路由到 Memory Agent，且 mem0 凭据已配置
- **WHEN** mem0 检索失败（超时/认证）
- **THEN** 降级为 `memoryMode=none` 继续回复，并记录失败用于观测。

#### Scenario: mem0 写入策略
- **GIVEN** 已路由到 Memory Agent，mem0 可用，且本轮包含高价值信息（如工具结构化结果或总结）
- **WHEN** memory node 写回 mem0
- **THEN** 将高价值信息写入 mem0；若写入失败，仍返回回复并记录 warning。

### Requirement: 召回/写回节点形态与提示注入
记忆召回与写回应组成 memory node：进入 Agent 前必须（MUST）先召回（短期+长期合并，旧→新注入提示，超长先丢长期再裁短期最旧），Agent 输出后必须（MUST）写回短期，长期可选写；工具提示必须使用 state 的有效 `userId`。

#### Scenario: 召回合并与超长裁剪
- **GIVEN** 已路由到 Memory Agent，短期和长期合并后超出提示长度限制
- **WHEN** memory node 注入提示
- **THEN** 优先丢弃长期记忆片段，再按旧→新裁剪短期最旧，保留最近 10 轮短期上限。

#### Scenario: 提示中的 userId 一致性
- **GIVEN** memory node 已加载上下文并进入 Agent/工具提示
- **WHEN** 构造工具调用提示
- **THEN** 使用 state 中的有效 `userId`（非占位符），保持与存储/检索一致。

### Requirement: 记忆相关观测元数据
每次追踪的 metadata 必须（MUST）包含 `userId`、`sessionId`、`agentId`、`traceId`、`memoryMode`（camelCase），便于区分 Memory/NoMemory 执行。

#### Scenario: Trace 元数据携带记忆模式
- **GIVEN** 一次调用使用 `memory_mode=langgraph` 或 `mem0`
- **WHEN** 该调用被上报到 tracing
- **THEN** metadata 中包含对应的 `memoryMode`，并附带用户/会话/Agent 标识。
