## MODIFIED Requirements

### Requirement: 聊天接口契约（内部与外部）
聊天接口 MUST 接受显式的 user/session 上下文，并在缺省时支持自动建会话，追踪元数据与 Langfuse 对齐；无论 Memory 还是 NoMemory，都需记录用户与助手消息。

#### Scenario: Memory 模式加载最近消息
- **GIVEN** 请求携带 `memory_mode` ≠ `none`
- **WHEN** 系统调用 LLM 进行推理
- **THEN** 系统 MUST 加载该会话最近 N 条消息（N 可配置，默认值须文档化）作为上下文；可按时间/条数截断以控制长度。
- **AND** NoMemory 模式 MUST 不加载历史上下文，但仍持久化消息。

### Requirement: 会话摘要
系统 MUST 支持为会话生成摘要，用于列表展示和快速预览；摘要存储于会话元数据中，不直接用于推理。

#### Scenario: 自动生成会话摘要
- **GIVEN** 会话消息累计超过阈值（消息数或字符数）
- **WHEN** 系统触发摘要生成（可异步）
- **THEN** 系统 MUST 生成长度约 50–120 字符的摘要，存储于 `sessions.summary`，并在会话列表/API 中返回；摘要基于已持久化消息（NoMemory/Memory 均可）。

#### Scenario: 摘要展示
- **WHEN** 客户端请求会话列表
- **THEN** 系统 SHOULD 返回摘要字段（若存在），用于前端展示；摘要缺失时可回退为首条/末条消息片段。

### Requirement: 会话删除与清理
系统 MUST 提供删除历史会话的能力，并保证归属校验；删除会话时，应同时删除关联消息（或标记软删），避免跨用户泄露。

#### Scenario: 用户删除自己的会话
- **GIVEN** 会话 `session_id` 属于用户 `U1`
- **WHEN** U1 调用 `DELETE /api/sessions/{session_id}`（需携带自身 `user_id`，可附带 `agent_key`/API Key）
- **THEN** 系统 MUST 校验归属并删除该会话及其消息（硬删或软删），返回 200/204；对非归属用户 MUST 返回 403/404。

#### Scenario: 列表过滤已删除会话
- **WHEN** 客户端调用 `GET /api/sessions?user_id=...`
- **THEN** 系统 MUST 不返回已删除的会话；如采用软删，可提供可选参数 `include_deleted=false`（默认）。
