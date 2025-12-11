## ADDED Requirements

### Requirement: 标准化 Agent 运行上下文
系统 MUST 在进入 Agent 图前将请求归一化为 state，包含 `user_id`、`session_id`、`agent_id`（或由 API Key 推导）、`memory_mode`（缺省为 `none`）、`trace_id`、`runtime_config`、用户消息，并向后续节点透传。

#### Scenario: ingress 封装运行态
- **GIVEN** 前端或外部请求携带 `user_id`，可选 `session_id`/`memory_mode`/`trace_id`/运行时覆盖
- **WHEN** 请求进入 Agent 图入口
- **THEN** state MUST 包含上述字段（缺省 `memory_mode=none`），并绑定到对应会话（缺失 `session_id` 时依赖 chat-session-management 自动创建并回传）
- **AND** 同一 run 的后续节点共享该 state，不需要重新解析请求参数。

### Requirement: 路由分支与澄清回退
系统 MUST 在路由阶段根据意图/规则选择目标 Agent/分支，无法判定时优先返回澄清而非盲目调用工具，并记录路由决策用于追踪。

#### Scenario: 路由无法判定时澄清
- **GIVEN** 用户消息缺乏可判定意图或同时命中多个分支
- **WHEN** 路由节点评估消息
- **THEN** 返回澄清问题或列出可选意图，不调用下游 Agent/工具
- **AND** 路由决策（含不确定原因）写入 trace 供调试。

### Requirement: MCP 工具调用契约
系统 MUST 通过 MCP 适配器调用工具，校验输入/输出 schema，工具失败或缺参时返回结构化错误给 Agent/响应器，而不是中断整个 run。

#### Scenario: 工具入参缺失的降级
- **GIVEN** Agent 请求调用 MCP 工具但缺少必填字段
- **WHEN** 适配器校验请求
- **THEN** 返回包含缺失字段信息的结构化错误，记录到 trace
- **AND** 响应器将降级消息返回给用户，运行继续收敛而非崩溃。

### Requirement: 流式输出与结束收敛
系统 MUST 提供开始/增量/完成/错误的流式事件；完成时落库助手最终回复并闭合追踪，错误时发送错误事件且仍需闭合 run。

#### Scenario: 流式回复并落库
- **GIVEN** Agent 生成流式回复
- **WHEN** 系统发送流事件
- **THEN** 先发送开始事件，再按 token/分片发送增量，最终发送完成事件，附带 `session_id`/`trace_id`
- **AND** 完成后将助手完整回复写入会话消息存储，并在 trace 中标记 run 结束。

#### Scenario: 运行失败的错误事件
- **GIVEN** 路由或工具调用发生错误
- **WHEN** 系统处理该错误
- **THEN** 发送错误事件并附带错误码/消息
- **AND** 在 trace 中记录失败原因并关闭 run，避免悬挂。
