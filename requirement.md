# 多用户多会话需求分析

## 现状
- 后端 `run_once` 已接受 `user_id`、`session_id`，但未持久化消息或会话；仅单轮执行，无对话上下文（记忆开关改为 `memory_enabled` 布尔）。
- SQLite 目前只存运行时配置（`runtime_config`），无会话/消息表。
- 前端始终使用硬编码 `user_id="demo-user"`、`session_id="demo-session"`，侧边栏的 New chat 按钮未绑定逻辑，历史列表未实现。
- Langfuse 回调已在元数据里附带 `user_id`、`session_id`，但缺乏与实际会话存储的联动。

## 目标
1) 支持多用户隔离：同一用户只能访问/操作自己的会话；跨用户不可见。
2) 支持多会话管理：新建会话、切换会话、查看历史列表、加载历史消息。
3) 前端 New chat 能创建全新 `session_id`，聊天区清空并绑定新会话；历史列表可点击切换；未传 `session_id` 的聊天请求必须自动创建新会话并返回该 ID。
4) 消息/会话持久化：至少存储 user/assistant 消息文本、时间戳，便于恢复上下文和展示摘要。
5) 与 Langfuse 元数据对齐：会话/用户信息与存储一致，便于追踪。
6) 兼容有/无记忆的 Agent：
   - NoMemory Agent 不使用历史上下文，但仍需要存储用户/助手消息，便于回放和前端展示。
   - Memory Agent 使用同一会话/消息接口，并在推理前加载历史。

## 数据模型（建议基于现有 SQLite；NoMemory 也会写入消息，仅在推理阶段不使用历史）
- `sessions` 表
  - `id` (TEXT, PK，UUID)
  - `user_id` (TEXT, 索引)
  - `title` (TEXT，可用首条用户消息或前端命名)
  - `memory_mode` (TEXT，默认 none)
  - `created_at` (INTEGER, epoch ms)
  - `updated_at` (INTEGER, epoch ms)
- `messages` 表
  - `id` (INTEGER, PK，自增)
  - `session_id` (TEXT, FK -> sessions.id, 索引)
  - `user_id` (TEXT，冗余用于校验)
  - `role` (TEXT: user/assistant/system)
  - `content` (TEXT)
  - `created_at` (INTEGER, epoch ms)
  - 可选：`trace_id`/`run_id` 与 Langfuse 关联

## 后端接口/流程（在 FastAPI 上扩展；NoMemory 也写入消息但不使用历史推理）
- `POST /api/sessions`：入参 `{ user_id, title?, memory_mode? }`，创建会话并返回 `{ session_id, ... }`。
- `GET /api/sessions?user_id=...`：返回当前用户的会话列表，字段含 id、title、updated_at、last_message_preview（可从 messages 表聚合）。
- `GET /api/sessions/{session_id}/messages`（可分页，如 `?limit=50&before=ts`）：校验 `user_id` 所属后返回消息列表。
- 聊天接口复用现有 `/api/chat` & `/api/chat/stream`，要求：
  - 校验 `session_id` 归属 `user_id`，不存在则返回 404/403。
  - 在调用 `graph.invoke` 前加载最近 N 条对话作为上下文（仅 Memory Agent 使用；NoMemory 可以不放入提示）。
  - 成功生成后写入用户与助手消息并更新会话（Memory/NoMemory 都写入，用于回放/展示）。
  - 流式接口结束后再落库助手完整回复（Memory/NoMemory 都写入）。
  - 若请求未提供 `session_id`，服务端必须创建新会话，响应体或首个流事件/响应 Header 返回新 `session_id` 供复用；无论 Memory/NoMemory，均需落库消息。
- 可选：`DELETE /api/sessions/{id}`（软删）；`PATCH /api/sessions/{id}` 重命名标题。

### 对外部请求的考虑（公共/合作伙伴接口）
- 聊天接口 `/ext/v1/chat`、`/ext/v1/chat/stream` 需要明确的参数契约：
  - `user_id`（必填，外部调用方传递其用户标识）
  - `session_id`（可选/必填取决于产品策略；若缺失可由服务端创建新会话并返回，会话 ID 应回传给外部以便后续复用）
  - `message`（必填），`memory_mode`（可选，默认 none），后续扩展可加入 `metadata`。
  - 对齐 Langfuse 元数据：写入 `user_id`、`session_id`、`memory_mode`。
- 认证与鉴权：
  - 需保留外部 API Key 检查（现有 `EXTERNAL_API_KEY`），并验证 `session_id` 归属 `user_id`。
  - 不信任外部传入的 `user_id` 进行跨用户访问；如有需要，可在合作方维度绑定租户/子账户。
- 版本与兼容：
  - 给外部接口保留路径前缀（如 `/ext/v1/`），后续升级可新增 `/ext/v2/` 而不破坏已有调用。
- 性能与限流：
  - 可以按 `user_id` 或 API Key 限流；NoMemory Agent 可不落库以降低存储开销，但会话 ID 仍需用于追踪与幂等。

### 参考 Dify / FastGPT 的对外模式
- 固定域名 + API Key 鉴权：
  - 提供统一入口（如 `POST https://<host>/ext/v1/chat`），调用方在 Header 里携带 `Authorization: Bearer <api_key>` 或 `X-API-Key: <api_key>`，类似 Dify/FastGPT。
  - API Key 与“应用/Agent”绑定：一个 Agent 可对应多把 Key，便于分发和撤销；后端需要维护 `api_keys` 表（key、agent_id、状态、限流策略、备注）。
- 会话标识与用户标识：
  - Dify/FastGPT 模式通常由调用方提供 `user`/`user_id` 用于区分终端用户；服务端可根据 `api_key` + `user_id` 生成/复用 `session_id`，也可允许调用方传入固定 `conversation_id`。
  - 需要保证 `session_id` 的作用域是 `api_key` 或 `agent_id` 内部，避免跨应用冲突。
- 路径/版本：
  - 保持 `/ext/v1/` 前缀，后续新增 `/ext/v2/` 时不破坏旧调用。
- 速率与配额：
  - 按 `api_key`（或 key + user_id 组合）做限流/计量，防止滥用；可记录调用次数与累计 token，用于账单和告警。
- 最小负担参数：
  - 让外部只需提供 `message`、`user_id`，可选 `conversation_id`（或 session_id）、`stream`、`metadata`；服务端自动注入 `agent_id`（由 API Key 关联）和默认配置。

## 前端行为
- 用户标识：
  - 初次访问生成 `user_id`（UUID）存 localStorage；后续请求均携带该 `user_id`，与后端校验保持一致。
  - 如后续接入登录，可替换为真实用户 ID。
- New chat 按钮：
  - 调用 `POST /api/sessions` 创建会话 -> 设为当前会话 -> 清空 `chatLog` -> 拉取空消息列表。
- 历史列表（侧边栏）：
  - 加载 `GET /api/sessions?user_id=...` 填充；展示 title + 更新时间；点击时调用 `GET /api/sessions/{id}/messages` 填充聊天记录并设置当前会话。
- 聊天发送：
  - 请求体携带当前 `user_id` 与 `session_id`；发送前在前端插入用户气泡，流式更新助手气泡；流完成后刷新该会话的更新时间（可直接更新本地列表）。
- 失败与状态：
  - 无有效会话时禁用发送或自动创建新会话。
  - 若后端返回 403/404，提示“会话不存在或无权限”，并回退到新建会话。

## 安全与一致性
- 后端所有会话/消息读写需校验 `user_id` 与 `session_id` 归属。
- 防止传入自定义 `user_id` 的跨用户访问：可在未来接入鉴权后由服务端从 token 解析 `user_id`，不信任前端传值。
- Langfuse 追踪：保持在 `config.metadata` 里附带 `user_id`、`session_id`，并将持久化的 `session_id` 对齐。

## 迭代建议
1) 先实现会话/消息表、创建与列表接口，前端接入 New chat + 列表加载 + 会话切换 + 消息落库（仍单轮回答）。
2) 如需多轮上下文，再在 `run_once` 前加载历史消息并构造 prompt/Graph state。
3) 若担心 SQLite 竞争，写入时使用事务，查询分页避免全表扫描。

## 下一步需求分析（拟投入）
1) Memory Agent 多轮上下文
   - 在 Memory 模式加载最近 N 条消息，构造提示（系统指令 + 历史对话 + 用户消息），并在 Langfuse 里记录 trace/run_id。
   - 需支持消息分页/游标，避免全量加载；可按时间或消息数限流。

2) 会话标题与摘要
   - 创建会话时若无标题，用首条用户消息前 32 字符；或后台按最新用户消息更新。
   - 会话列表展示最近一条消息摘要（可存冗余字段或查询 messages）。
   - 自动摘要：为长对话生成会话摘要，存储于 sessions 表（可增 `summary` 字段），在列表中展示；支持手动刷新摘要。
   - 摘要生成策略：
     - 触发时机：首次超过阈值消息数/字符数后异步生成；或用户主动触发。
     - 内容长度：控制在 50–120 字符，简述主题与关键信息。
     - NoMemory/Memory 一致：摘要基于已存消息，生成后落库，供前端展示，不直接用于推理。

3) 速率/配额与安全
   - 按 API Key + user_id 维度限流（QPS/日调用/Token 计量），返回 429。
   - API Key 管理：创建/禁用/吊销、备注、绑定 Agent，列表接口。

4) 清理与归档
   - 会话/消息清理策略（按时间或数量）；可软删。
   - DB 优化：分页查询索引、VACUUM 维护。

5) 前端体验
   - 在头部展示当前 user_id/可重置；会话标题可编辑；历史列表支持删除。
   - 对聊天请求失败的重试提示，流式中断时的错误文案。

6) 外部接口增强
   - 外部聊天响应体显式返回 `session_id`（JSON 字段），流式首包/首事件带 `session_id`。
   - 支持自定义 metadata 透传并落日志/追踪。
