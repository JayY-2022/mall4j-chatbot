## ADDED Requirements

### Requirement: 会话归属与隔离
系统 MUST 将每个会话限定在对应的 `user_id`（隐含绑定调用的 Agent/API Key），当用户或 Key 不拥有该会话时必须拒绝访问。

#### Scenario: 拒绝跨用户访问会话
- **GIVEN** 会话 `session_id` 属于用户 `U1`
- **WHEN** 请求携带 `user_id=U2`（或使用绑定到其他 Agent/租户的 API Key）
- **THEN** 系统必须返回 403/404，且不得泄露会话元数据或消息。

### Requirement: 会话生命周期接口
系统 MUST 提供会话生命周期接口，兼容 Memory 与 NoMemory Agent；无论开启记忆与否，会话消息都需持久化（仅在推理时是否使用历史上下文有差异）。记忆开关为布尔 `memory_enabled`。

#### Scenario: 创建与列出会话
- **WHEN** 客户端调用 `POST /api/sessions`，参数 `{ user_id, title?, memory_enabled? }`
- **THEN** 系统返回新的 `session_id` 并回显元数据；对 NoMemory Agent 可不落库，但接口必须返回合法 `session_id`。
- **AND** `GET /api/sessions?user_id=...` 仅返回该用户的会话，按 `updated_at` 排序。

#### Scenario: 读取会话消息（始终持久化）
- **WHEN** 客户端调用 `GET /api/sessions/{session_id}/messages` 且 `user_id` 匹配
- **THEN** 系统返回分页消息列表；NoMemory Agent 虽不使用历史上下文，但仍持久化并可返回历史。

### Requirement: 无 session_id 时自动建会话
系统 MUST 支持在请求未提供 `session_id` 时自动创建新会话，并将新 ID 返回给调用方，后续请求可复用；作用域限定在当前 API Key/Agent 与 `user_id` 组合内。

#### Scenario: 未携带 session_id 的聊天
- **WHEN** 请求 `/api/chat` 或 `/ext/v1/chat` 省略 `session_id`
- **THEN** 系统自动创建新会话，将新 `session_id` 写入响应体或首个流事件/响应 Header，并将会话限定在该 API Key/Agent 和传入的 `user_id` 下。
- **AND** NoMemory Agent 可以只返回标识而不持久化；Memory Agent 需要落库会话与消息。

### Requirement: 聊天接口契约（内部与外部）
聊天接口 MUST 接受显式的 user/session 上下文，并在缺省时支持自动建会话，追踪元数据与 Langfuse 对齐；无论是否开启记忆，都需记录用户与助手消息。记忆开关用 `memory_enabled` 表示。

#### Scenario: 携带 session 发送聊天
- **GIVEN** 调用 `/api/chat` 或 `/api/chat/stream`，参数 `{ user_id, session_id, message, memory_enabled? }`
- **WHEN** 该会话属于该用户
- **THEN** 系统处理消息，向追踪元数据附带 `user_id/session_id/memory_enabled`，并持久化用户与助手消息（未开启记忆时推理不加载历史）。

#### Scenario: 未提供 session_id
- **WHEN** 请求省略 `session_id`
- **THEN** 系统创建新会话，返回/流式输出回复，并在响应体或 Header 中包含新 `session_id` 供后续复用；无论 Memory/NoMemory，均持久化消息。

### Requirement: 外部 API Key 模式（参考 Dify/FastGPT）
外部聊天接口 MUST 通过绑定 Agent 的 API Key 认证，使用稳定 URL，并在该 Key/Agent 下管理会话。

#### Scenario: Bearer/X-API-Key 调用外部接口
- **GIVEN** 调用 `POST https://<host>/ext/v1/chat`（或 `/ext/v1/chat/stream`）
- **WHEN** Header 携带 `Authorization: Bearer <api_key>`（或 `X-API-Key`）
- **THEN** 系统校验 Key，解析目标 Agent，允许传入 `user_id` 与可选 `session_id`；缺失时创建新会话并限定在该 Key/Agent 下。
- **AND** 无效 Key 返回 401/403，不泄露会话信息。

### Requirement: 前端会话交互
UI MUST 通过会话接口创建/切换会话，并兼容 NoMemory Agent。

#### Scenario: New chat 按钮开启新会话
- **WHEN** 用户点击 “New chat”
- **THEN** 前端调用 `POST /api/sessions`（或发起不带 `session_id` 的聊天以自动创建），本地保存返回的 `session_id`，清空聊天记录，后续发送绑定该 `session_id`。

#### Scenario: 历史列表加载消息
- **WHEN** 用户从历史中选择某会话
- **THEN** 前端请求 `/api/sessions/{id}/messages` 并渲染消息；NoMemory Agent 场景需容忍空历史且不报错。
