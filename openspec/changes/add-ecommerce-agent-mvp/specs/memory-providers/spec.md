## ADDED Requirements
### Requirement: Selectable memory providers
平台必须（MUST）允许每个会话选择 `none`、`langgraph` 或 `mem0` 作为记忆提供方，并记录选择供观测使用。

#### Scenario: Provider applied to run
- **GIVEN** 请求以记忆提供方 `langgraph` 开始
- **WHEN** 处理第一轮消息
- **THEN** 图通过 LangGraph 记忆适配器读写
- **AND** 运行元数据中记录所选提供方以便追踪

### Requirement: LangGraph memory scope
LangGraph 记忆必须（MUST）按 `(user_id, session_id)` 将消息历史持久化（本地可用 sqlite，生产可用 Postgres），并在用户间隔离历史。

#### Scenario: Session history persists across days
- **GIVEN** 记忆模式 `langgraph` 开启且持久化后端可用（本地 sqlite 或 Postgres）
- **AND** 用户在之后的日期恢复相同的 `session_id`
- **WHEN** 新的一轮到达
- **THEN** 返回该用户该会期的历史给 Agent
- **AND** 其他用户或会期的历史不会混入

### Requirement: mem0 semantic recall
mem0 必须（MUST）为同一用户提供跨会话的语义检索，并防止跨用户泄露（本地默认以 ChromaDB 为向量库，可切换到 Milvus）。

#### Scenario: Cross-conversation recall via mem0
- **GIVEN** 记忆模式 `mem0` 已启用
- **AND** 用户在先前会话中提到某订单
- **WHEN** 用户开启新会期并再次询问该订单
- **THEN** mem0 检索会返回该会话的相关事实
- **AND** 不会检索到其他用户的记忆
