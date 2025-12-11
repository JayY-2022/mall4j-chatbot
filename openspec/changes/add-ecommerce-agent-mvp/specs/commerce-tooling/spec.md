## ADDED Requirements
### Requirement: Order data tools via MCP
平台必须（MUST）通过 MCP 提供订单状态与订单历史工具，接受明确标识并返回 Agent 可用的结构化数据。

#### Scenario: Order status lookup
- **GIVEN** MCP 工具 `getOrderStatus` 接受 `order_id` 和 `user_id`
- **WHEN** 订单支持 Agent 在对话中调用该工具
- **THEN** 工具返回结构化的订单状态（status、items、total、last_update）
- **AND** 无论对话是否启用记忆，该响应都可用

#### Scenario: Mocked order tool for testing
- **GIVEN** 当前测试阶段使用本地 Mock MCP 服务
- **WHEN** 订单支持 Agent 调用 `getOrderStatus`
- **THEN** Mock 返回固定/可配置的订单状态结构
- **AND** 该响应可在 LangGraph 流程中替代真实服务完成端到端验证

#### Scenario: Order tool invoked from graph
- **GIVEN** 路由节点将消息分派到订单 Agent
- **AND** 记忆模式已选定（none/langgraph/mem0）
- **WHEN** 订单 Agent 请求订单详情
- **THEN** 图调用 MCP 订单工具节点
- **AND** 工具请求/响应写入 Langfuse trace，并按记忆模式决定是否写回上下文

### Requirement: Product data tools via MCP
平台必须（MUST）通过 MCP 提供商品查询与商品目录检索工具，并定义输入/输出模式。

#### Scenario: Product detail fetch
- **GIVEN** MCP 工具 `getProductDetails` 接受 `product_id`
- **WHEN** 商品专家 Agent 请求商品信息
- **THEN** 工具返回结构化属性（name、price、availability、description）
- **AND** 启用记忆的会话可以缓存或复用响应，而无需改变工具行为

#### Scenario: Mocked product tool for testing
- **GIVEN** 当前测试阶段使用本地 Mock MCP 服务
- **WHEN** 商品专家 Agent 调用 `getProductDetails`
- **THEN** Mock 返回固定/可配置的商品属性结构
- **AND** 该响应可用于端到端流程验证，后续可切换到真实服务

#### Scenario: Product tool invoked from graph
- **GIVEN** 路由节点将消息分派到商品 Agent
- **AND** 记忆模式已选定（none/langgraph/mem0）
- **WHEN** 商品 Agent 请求商品详情或检索
- **THEN** 图调用 MCP 商品工具节点
- **AND** 工具请求/响应写入 Langfuse trace，并按记忆模式决定是否写回上下文
