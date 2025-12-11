## ADDED Requirements

### Requirement: Commerce MCP startup discovery
系统 MUST 仅支持真实商城 MCP 服务（SSE + 认证），在启动时完成健康检查与工具发现，健康服务才可暴露工具。

#### Scenario: Startup fetches tools and registers nodes
- **GIVEN** runtime_config 提供 `commerce-mcp` server 的 `sse_url` 与认证信息
- **WHEN** 应用启动完成首次健康检查与工具发现
- **THEN** 系统 MUST 缓存可用工具列表并将其注册为 LangGraph 工具节点
- **AND** 若健康检查失败则不暴露工具并记录不可用原因，待恢复后刷新缓存

### Requirement: Route-aware MCP tool binding
系统 MUST 将 `product`/`order` 路由绑定到指定 `server_id + tool`，调用前校验绑定与可用性。

#### Scenario: Product route resolves bound server/tool
- **GIVEN** route = `product` 且商品 Agent 绑定 `server=commerce-mcp`、`tool=getProductDetails`
- **WHEN** 图在商品节点发起工具调用
- **THEN** 调用 MUST 发送到绑定的 server/tool，并携带 trace_id、user_id、session_id、agent_id 元数据
- **AND** 若服务器不可用或未绑定，节点返回结构化错误并允许 Agent 生成澄清/降级回复而非中断 run

### Requirement: Order tool input/output contract
系统 MUST 将订单工具入参从 state 派生并校验，输出字段写入 trace/消息上下文供回复与记忆。

#### Scenario: Missing order_id blocked
- **GIVEN** state.user_id 存在且 route = `order`
- **WHEN** 调用 `getOrderStatus` 时缺少 `order_id`
- **THEN** 系统 MUST 拒绝调用并返回缺参错误，记录到 trace
- **AND** 调用不得访问 MCP 服务器

#### Scenario: Order result recorded
- **GIVEN** 提供了有效的 `order_id` 且 MCP 调用成功
- **WHEN** 工具返回 `status/items/total/last_update`
- **THEN** 系统 MUST 将结果写入 trace/span，并作为结构化数据供 Agent 回复或记忆（若启用）

### Requirement: Structured error handling and tracing
系统 MUST 对超时/认证失败/工具错误返回结构化错误并闭合 Langfuse span；不使用 mock 回退。

#### Scenario: Tool timeout returns structured error
- **GIVEN** 工具调用超时配置为 5s
- **WHEN** MCP 服务器 5s 内无响应
- **THEN** 系统 MUST 返回包含 server_id/tool_name/status=timeout 的结构化错误并闭合 span
- **AND** 允许 Agent 生成澄清/降级回复，但不得切换到 mock 数据源
