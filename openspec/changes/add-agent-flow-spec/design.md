# 设计：通用 Agent 流程

## 范围与目标
- 定义与业务无关的 Agent 流程形态：入口上下文、路由分支、Agent 节点、MCP 工具调用、流式返回与失败兜底。
- 与已有能力对齐：会话/消息归属（chat-session-management）、记忆模式（memory-providers）、Langfuse 追踪（observability）。
- 不改变电商示例的具体 Agent，仅提供通用约束，可复用到其他领域。

## 图阶段与状态
- **Ingress**：标准化运行态，将 `user_id`、`session_id`、`agent_id`（或由 API Key 推导）、`memory_mode`、`trace_id`、`runtime_config`、用户消息封装为初始 state；缺省值（如 `memory_mode=none`）在此落地。
- **Router**：按意图/规则选择分支，记录决策元数据；无法判定时走澄清分支，不盲目调用工具。
- **Agent 节点**：业务/角色特定的 LLM 调用，可使用默认或覆盖的模型；遵循 state 中的记忆模式决定是否加载上下文。
- **工具节点（MCP）**：通过 schema 校验输入/输出，失败时返回结构化错误供 Agent/响应器处理，不崩溃整个 run。
- **Responder / Streamer**：将 Agent 结果流式发送给前端/调用方，产生开始/增量/完成/错误事件；最终消息写入会话存储并在 Langfuse trace 中闭合。

### State 结构（入口与贯穿）
- `user_id` / `session_id`: 绑定会话与隔离；缺失 session 时借助 chat-session-management 自动创建。
- `agent_id` 或由 API Key 推导的租户/应用标识：决定工具绑定、配置作用域、追踪隔离。
- `memory_mode`: `none|langgraph|mem0`，用于是否加载历史；默认 `none`。
- `trace_id`: 贯穿 Langfuse 追踪，创建/闭合 span；可由前端传入或服务端生成。
- `runtime_config`: LLM 选择、工具/端点覆盖、超时等运行时参数；在各节点只读使用。
- `message`: 当前用户输入；额外元数据如语言/渠道可附在 payload。

### 路由与分支策略
- 优先依据显式规则/意图分类；冲突或低置信时返回澄清而非继续下游。
- 路由决策（选择的分支、置信度、拒绝原因）写入 trace，便于调试与评测。
- 支持短路：当检测到安全/鉴权失败时直接返回错误事件，不进入 Agent 分支。

### Agent 节点行为
- 选择模型：默认模型可被 runtime_config 覆盖；每个 Agent 可有专属 LLM。
- 记忆加载：仅在 `memory_mode!=none` 时加载最近 N 条消息（由 memory-providers 定义默认/上限）。
- 提示组成：系统提示 + 记忆上下文（条件）+ 当前用户消息 + 工具结果（如有）；在 trace 中记录提示版本或摘要。

### 工具节点（依赖 mcp-tooling 能力）
- 在调用前执行 schema 校验；未通过返回结构化错误（不抛异常）。
- 解析绑定：依据 `agent_id`/租户与绑定列表确定可调用的工具；禁止未绑定或跨服务器的调用。
- 调用时透传 `trace_id/user_id/session_id/agent_id`，并将 server_id/tool_name/延迟写入 trace。
- 超时/服务错误：返回可读错误，Agent 可决定澄清/降级回复，流程继续收敛。

### 流式事件契约
- 事件类型：`start`（含 session_id/trace_id）、`delta`（分片）、`end`（完整响应 + session_id）、`error`（错误码/消息）。
- 顺序：start → 0..n delta → end | error。错误发生时仍需闭合 trace run。
- 落库：在 `end` 后写入助手完整消息并更新会话 `updated_at`；`error` 不落库助手回复。

### 失败与降级
- 路由无法判定：返回澄清提示，记录原因，不继续下游。
- 工具失败/超时：返回结构化错误，Agent 生成降级回复；不终止 run。
- 上下游错误都需发出 `error` 事件并闭合 trace（状态=error），避免悬挂。

## 协同与约束
- **会话/记忆**：入口绑定 session，Memory 模式在 Agent 前加载最近消息，NoMemory 仅写入消息；所有模式都落库用户/助手消息供回放。
- **配置与追踪**：state 携带 runtime_config（LLM、工具、端点）与 trace_id，贯穿各节点；工具与 Agent 调用必须写入追踪。
- **失败兜底**：路由或工具失败时返回用户可读的降级消息，同时在 trace 中记录错误；可选重试/重路由策略。

## 非目标
- 不定义具体业务 Agent（如商品/订单）；
- 不涉及部署与性能优化；
- 不新增存储结构，仅重用会话/消息/配置存储。
