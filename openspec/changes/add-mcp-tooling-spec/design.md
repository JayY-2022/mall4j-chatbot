# 设计：MCP 工具接入（SSE）与 LangGraph 工具节点适配

## 目标与范围
- 面向通用 Agent 场景定义 MCP 工具接入的技术方案：SSE 通道（非 stdio）、多服务器注册/健康、工具发现与缓存、按 Agent/租户/API Key 的允许列表绑定、LangGraph 工具节点适配与调用时解析。
- 协同能力：`agent-flow`（图入口 state、路由、工具节点）、`chat-session-management`（user/session 归属）、`memory-providers`（记忆模式不影响工具调用，但需透传元数据）、观测（Langfuse 追踪）。
- 非目标：部署层面的反向代理或 TLS、UI 配置界面；不提供 Mock 工具或假数据，默认连接真实 MCP 服务器与其工具。

## 关键设计点

### 1) MCP 服务器注册/健康（SSE）
- 配置项：`server_id`（唯一）、SSE 端点 URL、认证信息（token/header）、可选代理/超时。
- 建链：使用 SSE 客户端与 MCP 服务器握手，获取工具列表（名称/描述/版本/schema），缓存至内存与持久化表；连接失败时指数退避重连。
- 健康检查：定期 ping/心跳或基于 SSE 断线事件；不可用状态下不暴露其工具，重连成功后恢复。

### 2) 工具目录与允许列表
- 目录：缓存每个 server 的工具元数据（工具名、schema、版本、last_seen）供校验与路由。
- 绑定：`agent_id` 或 `api_key`/租户维度的允许列表记录 (`server_id`, `tool_name`, optional aliases)；调用前基于绑定校验，拒绝未绑定工具。

### 3) LangGraph 工具节点适配
- 注册：在图初始化阶段读取绑定与目录，为每个可用的 MCP 工具生成 LangGraph 工具节点（可 lazy 注册：在调用时解析 server+tool 并动态创建调用器）。
- 调用：节点根据 state 中的 `agent_id`/租户信息解析绑定，确定目标 `server_id` 与工具；执行前做输入 schema 校验，调用时附带 trace/user/session/agent 元数据；输出进行 schema 校验；错误返回结构化对象而非抛异常，便于 Agent 生成澄清/降级回复。
- 超时/重试：每次调用带超时；可配置重试（幂等工具）或直接返回可读错误。

### 4) 多 MCP 服务器隔离
- server_id 作为命名空间；重名工具必须通过 `server_id.tool_name` 或绑定映射解析，确保调用不会跨服务器串用。
- 健康状态与追踪分服务器记录，某一服务器故障不阻塞其他服务器的工具节点。

### 5) 追踪与审计
- 在 Langfuse trace/span 中记录：`trace_id/user_id/session_id/agent_id/server_id/tool_name/schema_version`, 开始/结束时间、输入校验结果、状态（ok/error/timeout），不记录密钥。
- 失败/超时也需闭合 span，返回给 Agent 的错误保持用户可读。

## 数据与接口示意（后续实现用）
- 表/配置：
  - `mcp_servers(server_id, sse_url, auth_header, status, last_checked, retry_backoff)`
  - `mcp_tools(server_id, tool_name, version, input_schema, output_schema, last_seen)`
  - `mcp_bindings(agent_id|api_key, server_id, tool_name)`
- 后端接口（未来实现参考）：CRUD 注册/启停 MCP 服务器、刷新工具列表、绑定管理；工具调用走 LangGraph 节点内部，无需额外 HTTP。

## 风险与缓解
- SSE 断线/网络抖动：使用重连与退避，健康状态屏蔽不可用工具。
- 目录与绑定不一致：在调用时双重校验 server + tool 是否在缓存且通过绑定。
- 重名工具：强制解析 server_id 作用域；允许别名映射但需唯一。
- 超时/长调用：统一超时配置，避免阻塞图，返回降级消息。
