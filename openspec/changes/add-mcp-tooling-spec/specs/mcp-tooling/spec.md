## ADDED Requirements

### Requirement: MCP 服务注册、SSE 连接与健康
系统 MUST 支持对 MCP 服务器进行注册（URL、认证、可用工具枚举），通过 SSE 通道（非 stdio）完成握手/发现并做健康检查；不可用的服务不得暴露其工具。

#### Scenario: SSE 握手并发现工具列表
- **GIVEN** 管理员配置一个 MCP 服务器（含认证信息与 SSE 端点）
- **WHEN** 系统通过 SSE 连接完成握手/发现流程
- **THEN** 系统 MUST 拉取该服务器的工具列表（名称、描述、输入/输出 schema、版本）并缓存
- **AND** 若健康检查或 SSE 建链失败（超时/401/404/断线），应标记不可用并不向 Agent 提供这些工具，必要时尝试指数退避重连。

### Requirement: 工具允许列表与绑定
系统 MUST 将 MCP 工具按 Agent 或租户/API Key 进行允许列表绑定，路由节点与 Agent 工具节点只能调用已绑定的工具，禁止跨租户/跨 Agent 泄露。

#### Scenario: 拒绝未绑定工具调用
- **GIVEN** Agent A 仅绑定工具 `getOrderStatus`
- **WHEN** Agent A 请求调用 `searchProducts`（未绑定）
- **THEN** 系统 MUST 拒绝该调用并返回 403/错误码，记录到追踪
- **AND** 该工具对其他 Agent 或租户的绑定不受影响。

### Requirement: 输入/输出 schema 校验
系统 MUST 在调用 MCP 工具前后执行 schema 校验，缺参或类型不符时返回结构化错误，避免不确定的 Agent 行为。

#### Scenario: 入参缺失的校验失败
- **GIVEN** 工具 schema 要求字段 `order_id` 为必填字符串
- **WHEN** Agent 传入缺少 `order_id` 的调用
- **THEN** 适配器 MUST 拒绝调用并返回包含缺失字段说明的错误对象
- **AND** 将错误写入 trace，Agent 可根据错误生成澄清回复。

### Requirement: 调用超时与错误降级
系统 MUST 为 MCP 调用设置超时与重试/降级策略，超时或服务错误时返回可读错误并不中断整次对话运行。

#### Scenario: MCP 调用超时
- **GIVEN** 工具调用配置了 5s 超时
- **WHEN** MCP 服务器在 5s 内无响应
- **THEN** 系统 MUST 返回超时错误并提示可重试/改用降级回答
- **AND** 继续运行后续节点（如澄清或默认回复），而不是终止整个 run。

### Requirement: 追踪与审计元数据
系统 MUST 在 MCP 工具调用中透传并记录 `trace_id`、`user_id`、`session_id`、`agent_id`、工具名、延迟/结果，避免记录敏感凭据；失败与成功都要闭合 span。

#### Scenario: 记录工具调用追踪
- **GIVEN** 会话携带 `trace_id`、`user_id`、`session_id`、`agent_id`
- **WHEN** Agent 工具节点调用 MCP 工具
- **THEN** 追踪中 MUST 记录工具名、输入校验结果、开始/结束时间、成功或错误状态
- **AND** 响应中不得包含密钥等敏感信息，失败也需闭合 span。

### Requirement: LangGraph 工具节点接入
系统 MUST 提供适配层将 MCP 工具注册为 LangGraph 工具节点，可在图初始化或运行时按绑定关系注入；调用时根据绑定解析目标 MCP 服务器与工具。

#### Scenario: 将 MCP 工具注册为节点
- **GIVEN** MCP 服务器暴露工具 `getOrderStatus`，Agent A 已绑定该工具
- **WHEN** 图初始化或运行时装载工具节点
- **THEN** 系统 MUST 生成对应的 LangGraph 工具节点，调用时解析到绑定的 MCP 服务器并通过 SSE 通道调用
- **AND** 若绑定缺失或服务器不可用，节点返回结构化错误并允许 Agent 生成降级回复。

### Requirement: 多 MCP 服务器并行接入
系统 MUST 支持多个 MCP 服务器的并行注册/使用，按 server_id 或别名区分，绑定与健康状态互不影响；路由/Agent 可根据绑定选择具体服务器上的工具。

#### Scenario: 多服务器隔离与选择
- **GIVEN** 配置了 `serverA` 和 `serverB` 两个 MCP 服务器，分别暴露部分重名工具
- **WHEN** Agent 发起工具调用
- **THEN** 系统 MUST 根据绑定解析到具体服务器（如 `serverB.searchProducts`），并只在该服务器上调用；`serverA` 故障不影响 `serverB` 的调用
- **AND** 健康检查结果与追踪应区分服务器标识。
