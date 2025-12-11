## 目标
- 基于 LangGraph 1.0.3 定义电商多 Agent 助手的 MVP 架构。
- 支持在保持聊天流式体验的前提下，围绕记忆策略（无记忆、LangGraph 记忆、mem0）做实验。
- 集成 Langfuse（追踪、提示管理、评测），便于在不同 LLM 间对比 Agent 行为。
- 提供前端/配置面板，允许动态设置 LLM、Langfuse 地址、mem0 地址、MCP 服务器。
- 对外暴露规范化 API，便于被其他电商系统调用。
- 确定技术栈：后端使用 uv 管理的 Python（LangGraph 1.0.3 + LangChain + OpenAI 为默认 LLM），前端使用 React 并可配置 API 基路径以适配部署。

## 方法
- 使用 LangGraph 编排少量 Agent（路由/分发、商品专家、订单支持）及共享工具。
- 前端通过流式聊天接口通信；请求带 `user_id`、`session_id` 用于记忆作用域和追踪关联。
- 配置项：选择的 LLM（全局默认，可按 Agent 覆盖）、记忆提供方（none | langgraph | mem0）、启用的工具集；前端管理运行时配置（LLM、Langfuse、mem0、MCP 端点），后端提供校验与持久化接口。
- 本地验证阶段默认使用 sqlite（状态/会话）与 ChromaDB（向量检索）；接口抽象兼容切换到 Postgres + Milvus。
- 首先上线“前端 + 无记忆”的 LangGraph 流程，确认端到端流式链路；再开启记忆提供方切换实验。
- 提供面向外部电商系统的规范化 API（鉴权/路由/错误码），与前端接口解耦。
- 后端依赖由 uv 管理，便于隔离与重复安装；LLM 走 OpenAI 接口（后续可扩展），调用链通过 LangChain 封装。
- 前端 React 需支持可配置的 API 基路径（如 `/api` 或反向代理前缀），以便部署时路由调整。

## LangGraph 节点拓扑与路由
- 入口/收集节点（Ingress）：接收用户消息、trace id、`user_id`、`session_id`、memory_mode、LLM 选择，将上下文封装为初始 state。
- 路由节点（Router）：基于用户意图/消息关键词和可用工具决定走商品专家或订单支持分支；若无法判定，则回退到澄清提示。
- Agent 节点：
  - 商品专家 Agent：偏向产品信息查询/推荐，优先调用产品工具。
  - 订单支持 Agent：处理订单状态/售后，优先调用订单工具。
- 工具调用节点：封装 MCP 工具调用（`getProductDetails`/`searchProducts`、`getOrderStatus`/`getOrderHistory`），记录请求/响应到 Langfuse trace。
- 记忆挂载节点：在进入 Agent 前从选定的记忆提供方拉取上下文（none/langgraph/mem0），在 Agent 完成后写回；对无记忆模式跳过。
- 汇总/结束节点：收集 Agent 输出，流式返回前端，更新 trace；如有需要，写入记忆。
- 错误/超时分支：在工具或 Agent 失败时生成可观测的故障节点，并返回可重试或告警信息。

## 记忆策略
- **无记忆：** 只使用当前轮对话，轮次间不保留状态。
- **LangGraph 记忆：** 依赖绑定 `(user_id, session_id)` 的内置消息历史，可选 TTL 防止上下文膨胀；通过 Postgres 持久化以支持跨天连续性。
- **mem0：** 针对同一用户跨会话的语义检索，可开关跨用户检索；连接器需处理基于 Postgres 的向量存储配置。
- 记忆提供方在会话开始时选定；Agent 通过统一接口访问，行为差异源于提供方而非图逻辑。

## 可观测与提示
- 为每个 LangGraph 节点、工具调用、流式分片打 Langfuse 追踪，沿用前端传入的 trace id。
- 通过 Langfuse 提示管理获取提示，记录版本 id 到追踪；允许在相同提示版本下并行对比多种 LLM。
- 启用 Langfuse 评测钩子，便于离线回放对话或基准数据集并打分，无需前端参与。

## 配置与前端
- 前端提供配置界面输入与验证：LLM 选择、Langfuse API 地址/密钥、mem0 地址、MCP 服务器地址；保存后更新后端配置。
- 后端提供配置读取/写入 API，落地到可替换的存储（本地 sqlite，后续可迁移到 Postgres）。
- 配置生效需在 LangGraph 初始化/请求入口处加载，支持热更新或重启加载。

## 通过 MCP 的电商工具
- 提供订单查询（状态、历史）与商品数据（详情、检索）的 MCP 工具，定义明确的输入/输出模式；测试阶段用 Mock 数据打通流程。
- 工具可被任意 Agent 调用，且在无状态与启用记忆的运行中都安全可用。

## 部署说明
- Docker Compose 应包含应用、Langfuse，以及默认的 sqlite + ChromaDB 运行模式；mem0 可作为同一栈的服务，或接入托管实例；提供切换到 Postgres + Milvus 的配置占位。
- 机密/密钥通过环境变量注入；生产级加固（TLS、鉴权）不在本次 MVP 范围。
- 当前测试阶段全部在本地运行，默认使用本地服务与存储，无需外部托管依赖。
- 后端环境与依赖通过 uv 管理；前端 React 构建需考虑 API 反向代理或基路径配置。
