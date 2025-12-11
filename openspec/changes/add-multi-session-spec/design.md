# 设计：多用户/多会话聊天接口（参考 Dify/FastGPT）

## 范围
- 按 `chat-session-management` 规范实现后端会话/消息接口、自动建会话、外部 API Key 模式；前端支持新建/切换会话。
- 当前 Agent 默认 NoMemory：会话和消息仍需持久化，只是在推理时不加载历史上下文；Memory Agent 会加载历史。现有实现需调整：NoMemory 分支也要写入 messages（目前代码跳过）。

## 数据模型（SQLite，复用现有 config.db）
- `sessions`
  - `id` TEXT PK (UUID)
  - `user_id` TEXT, idx
  - `agent_key` TEXT，可存关联的 API Key/Agent 标识
  - `title` TEXT
  - `memory_mode` TEXT
  - `created_at` INTEGER ms
  - `updated_at` INTEGER ms
- `messages`
  - `id` INTEGER PK
  - `session_id` TEXT, idx
  - `user_id` TEXT
  - `role` TEXT (user/assistant/system)
  - `content` TEXT
  - `created_at` INTEGER ms
  - 可选 `trace_id`/`run_id`
- 迁移：启动/初始化时建表；无历史数据依赖。

## 后端 API 设计（FastAPI）
- `POST /api/sessions`：body `{ user_id, title?, memory_mode? }` -> 返回 `session_id` 等元数据（消息写入随聊天发生）。
- `GET /api/sessions?user_id=...`：按 `updated_at` 返回列表（过滤当前 user）。
- `GET /api/sessions/{id}/messages?limit=50&before=ts`：校验归属；无论 Memory/NoMemory，均可返回历史记录。
- 聊天 `/api/chat` `/api/chat/stream`：
  - 校验 `user_id`、`session_id` 归属；缺省 `session_id` 时自动创建并在响应体（或 SSE 首事件）返回。
  - 无论 `memory_mode`，都写入 user/assistant 消息，更新 `sessions.updated_at`，首条用户消息可填充标题；区别在于推理阶段是否加载历史（Memory 加载，NoMemory 不加载）。
- 外部 `/ext/v1/chat` `/ext/v1/chat/stream`：
  - 认证：沿用现有 `EXTERNAL_API_KEY`；接口形态同内部；后续可扩展按 API Key -> Agent/tenant。
  - 作用域：将 `agent_key` 绑定到 session，校验 `session_id` 时同时匹配 `agent_key`。

## 前端设计
- 持久化 `user_id`（localStorage，若无则生成 UUID）。
- “New chat” 点击：调用 `POST /api/sessions`，设置当前 `session_id`，清空 chatLog。
- 侧边栏历史：`GET /api/sessions?user_id=...` 填充，点击时加载 `/api/sessions/{id}/messages`；无历史则显示空态。
- 发送聊天：请求体带 `user_id`、当前 `session_id`（若空则让后端自动建），收到新 `session_id` 时更新前端状态。
- NoMemory 场景：仍存历史并可展示，只是在推理时不使用历史作为上下文。

## 其他
- Langfuse：保持 metadata `{user_id, session_id, memory_mode}`，可将 session_id 保存于会话表，与追踪对齐。
- 限流/配额：先不实现，仅预留 `agent_key` 字段方便后续。
