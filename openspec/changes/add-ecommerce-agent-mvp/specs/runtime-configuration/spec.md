## ADDED Requirements
### Requirement: Frontend runtime configuration
前端必须（MUST）提供运行时配置界面，允许设置 LLM 选择、Langfuse 地址与密钥、mem0 地址、MCP 服务器地址，并在提交前做必填与格式校验。

#### Scenario: Update runtime endpoints
- **GIVEN** 管理页面显示当前 LLM、Langfuse、mem0、MCP 配置
- **WHEN** 用户修改这些值并提交
- **THEN** 前端校验格式（地址、必填、凭据）通过后发送到后端配置接口
- **AND** 配置变更被持久化并在后续请求中生效

### Requirement: Config persistence and reload
配置必须（MUST）持久化到可替换的数据层（本地默认 sqlite），并支持在后端加载到 LangGraph/工具初始化中，且预留切换到 Postgres 的连接配置。

#### Scenario: Persisted config survives restart
- **GIVEN** 后端已使用 sqlite 持久化配置并提供切换到 Postgres 的 DSN 配置项
- **WHEN** 服务重启后加载配置
- **THEN** 之前保存的 LLM、Langfuse、mem0、MCP 设置被恢复
- **AND** LangGraph 与工具初始化使用加载的配置，无需重新输入

### Requirement: API base path configurability
前端必须（MUST）支持配置 API 基路径（如 `/api` 或反向代理前缀），与后端路由保持一致，避免部署时路由不匹配。

#### Scenario: Adjust API base path for deployment
- **GIVEN** 部署环境需要将后端路由挂载到 `/api`
- **WHEN** 管理配置中更新 API 基路径并保存
- **THEN** 前端后续请求使用新的基路径访问后端
- **AND** 后端路由配置与前端基路径一致，不出现 404 或跨域错误
