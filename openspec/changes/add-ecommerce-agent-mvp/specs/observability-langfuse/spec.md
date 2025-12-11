## ADDED Requirements
### Requirement: Langfuse trace coverage
所有 LangGraph 运行必须（MUST）产出 Langfuse 追踪，覆盖每个 Agent 节点、工具调用与流式 token 批次，并复用前端提供的 trace id。

#### Scenario: Traced streamed conversation
- **GIVEN** 前端随聊天请求传入 trace id
- **WHEN** 图路由会话并流式输出 token
- **THEN** 使用该 id 创建 Langfuse 追踪
- **AND** 每个 Agent 步骤、工具调用、流式分片作为子 span 记录时间元数据

### Requirement: Prompt version management
Agent 所用提示必须（MUST）从 Langfuse 提示管理获取，并在追踪中记录版本标识，以支持多 LLM 对比。

#### Scenario: Prompt version logged
- **GIVEN** 提示已在 Langfuse 版本化
- **WHEN** 路由与订单 Agent 为一次运行获取提示
- **THEN** 提示版本 id 被写入追踪元数据
- **AND** 响应包含提示版本，便于评测按提示+模型归组

### Requirement: Evaluation hooks
系统必须（MUST）支持 Langfuse 的评测运行，可回放对话或基准并为 Agent 响应打分，无需前端参与。

#### Scenario: Offline evaluation run
- **GIVEN** Langfuse 中已有评测数据集
- **WHEN** 评测任务通过图回放对话
- **THEN** 分数与批注写入 Langfuse
- **AND** 运行记录该评测使用的记忆模式与 LLM 选择
