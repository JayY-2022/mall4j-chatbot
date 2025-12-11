## ADDED Requirements
### Requirement: Multi-Agent Streaming Conversations
助理必须（MUST）通过包含路由/分发、商品专家、订单支持等角色的 LangGraph 1.0.3 图路由客服对话，并向前端流式输出回复。

#### Scenario: Streamed chat with agent routing
- **GIVEN** 聊天请求包含 `user_id`、`session_id`、消息文本
- **AND** 运行时已配置路由、商品、订单代理
- **WHEN** 会话开始
- **THEN** 图会以 token/事件形式持续向前端流式输出部分回复直至结束
- **AND** 每个代理步骤都使用已配置的记忆提供方接口（见 `memory-providers`）

### Requirement: Router-driven branch selection
路由节点必须（MUST）根据意图或关键词将消息分派到商品专家或订单支持 Agent；无法判定时返回澄清提示而非盲目调用工具。

#### Scenario: Router selects product agent
- **GIVEN** 消息包含商品查询意图（如“这款鞋有 42 码吗”）
- **WHEN** 路由节点评估该消息
- **THEN** 将请求分派到商品专家 Agent
- **AND** 订单 Agent 不被调用

#### Scenario: Router requests clarification
- **GIVEN** 消息意图无法判定
- **WHEN** 路由节点评估该消息
- **THEN** 返回澄清问题而非调用工具
- **AND** 记录该结果到 Langfuse trace

### Requirement: Configurable LLM assignment
运行时必须（MUST）支持默认 LLM，并能在请求时对单个 Agent 进行覆盖。

#### Scenario: Agent-specific LLM override
- **GIVEN** 默认 LLM 为模型 A，订单 Agent 覆盖为模型 B
- **WHEN** 图将一轮请求路由到订单 Agent
- **THEN** 订单 Agent 使用模型 B 生成
- **AND** 其他 Agent 在同一会话中继续使用模型 A

### Requirement: Memory-mode aware orchestration
对话流程在构建提示和调用工具时必须（MUST）遵循每个会话的记忆模式（`none`、`langgraph`、`mem0`）。

#### Scenario: No-memory session
- **GIVEN** 会话以记忆模式 `none` 开始
- **WHEN** 用户发送多轮消息
- **THEN** 图在提示和工具上下文中省略历史轮次
- **AND** 追踪中记录 `memory_mode=none` 以便后续分析
