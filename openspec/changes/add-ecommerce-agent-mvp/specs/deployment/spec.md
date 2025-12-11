## ADDED Requirements
### Requirement: Docker Compose dev stack
项目必须（MUST）提供 Docker Compose 栈，启动应用、Langfuse，以及可选的 mem0 服务以供本地/开发调试，并默认使用 sqlite + ChromaDB 以便快速验证。

#### Scenario: Compose bootstraps services
- **GIVEN** 已提供必需的环境变量
- **WHEN** 开发者执行 `docker compose up`
- **THEN** 应用、Langfuse 服务启动并默认连接 sqlite + ChromaDB 处理聊天请求
- **AND** mem0 可通过配置启用，无需额外代码改动

### Requirement: Environment-driven configuration
服务配置必须（MUST）依赖环境变量（LLM 凭据、数据库/向量库 URL、Langfuse 密钥），并提供示例文件指导设置。

#### Scenario: Sample env wiring
- **GIVEN** 开发者复制 `.env.example` 并填入各提供方密钥、数据库/向量库地址（默认 sqlite/ChromaDB，可切换到 Postgres/Milvus）
- **WHEN** 启动 Compose 栈
- **THEN** 应用读取所填配置，无需修改代码
- **AND** Langfuse、记忆提供方、向量库按这些设置完成连接

### Requirement: Storage extensibility
部署必须（MUST）保留从本地 sqlite + ChromaDB 切换到 Postgres + Milvus 的配置接口且无需修改业务代码。

#### Scenario: Swap storage backends
- **GIVEN** `.env.example` 提供 sqlite/ChromaDB 与 Postgres/Milvus 的配置占位
- **WHEN** 开发者将环境变量从默认值切换到 Postgres/Milvus
- **THEN** 应用与记忆提供方改用新后端运行
- **AND** 无需调整 LangGraph 流程或 Agent 逻辑
