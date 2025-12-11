# 变更：集成商城 MCP 工具到 LangGraph 流程

## 原因
- 商城已有 MCP 工具（订单、商品等）可用，但当前 LangGraph 流程仍依赖本地 Mock 或静态数据，未接入真实 MCP 服务。
- `add-mcp-tooling-spec` 定义了通用 MCP 接入，`add-ecommerce-agent-mvp` 定义了电商工具能力，但缺少将真实商城 MCP 服务接入图的端到端约束与验证。
- 需要明确配置、绑定、校验、观测与降级策略，避免集成阶段反复返工，保障工具调用对话可用性。

## 变更内容
- 新增能力 `ecommerce-mcp-integration`，覆盖：
  - 商城 MCP 服务接入：SSE/认证/健康检查、工具发现与缓存，程序启动时加载可用工具并固定为 LangGraph 工具节点。
  - LangGraph 集成：路由/Agent 节点调用商品/订单工具时解析绑定、执行输入校验、错误降级，并透传元数据。
  - 数据契约：明确订单/商品工具的入参来源、输出字段落库/trace/前端格式要求。
  - 验证与观测：Langfuse 追踪、错误可读化、端到端回归（含超时/未绑定/服务器不可用）。
- 不含具体实现，仅新增规范、设计与任务。

## 影响
- 新增能力：`ecommerce-mcp-integration`（引用 `mcp-tooling`、`commerce-tooling`、`agent-flow`）。
- 受影响代码：无（后续实现预计涉及 runtime config、LangGraph 工具节点、MCP 客户端与配置持久化）。
