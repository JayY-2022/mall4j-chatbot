# 设计：商城 MCP 工具集成 LangGraph

## 范围与关联
- 针对已有商城 MCP 工具（订单/商品），将其接入 LangGraph 流程。
- 引用：`mcp-tooling`（通用接入/绑定/健康）、`commerce-tooling`（工具定义）、`agent-flow`（state 与路由）。
- 非目标：部署真实商城 API、自建 MCP 服务器代码、前端 UI 改造。

## 关键设计点

### 1) 运行时配置与源选择
- runtime_config 提供单一真实商城 MCP server 配置：`commerce_mcp.server`（server_id、sse_url、auth_header/token、timeout、tools）。
- 程序启动时即发起健康检查与工具发现，缓存工具列表并在图中注册对应节点；服务器不可用时不暴露工具，待恢复后刷新缓存。

### 2) 绑定与工具解析
- 绑定按 `agent_id`（product/order）+ 可选 `api_key` 指定可用工具（getProductDetails、searchProducts、getOrderStatus、getOrderHistory）。
- Graph 调用前由适配器基于当前 state（agent_id）解析目标 `server_id` 与工具；重名工具需 server 作用域或绑定别名。
- 未绑定或服务器不可用时返回结构化错误，触发澄清/降级路径而非中断整个 run。

### 3) LangGraph 节点接入
- 在图初始化或首次调用时生成工具节点：输入校验 -> 调用 MCP -> 输出校验 -> 写入 trace + state（messages/memory metadata）。
- 商品/订单 Agent 节点通过同一调用适配器获取结构化结果，prompt 模板仅消费结构化 dict，避免依赖自由文本。
- 记忆模式：`none` 不写入历史；其他模式将工具结果作为系统消息或元数据持久化供后续轮次复用。

### 4) 错误与降级策略
- 工具调用默认超时 5s（可配置），幂等查询可选重试；失败返回可读错误对象。
- 服务器不可用/401/404：屏蔽该服务器工具，记录 trace，并返回澄清/降级回答（不回退 mock）。
- 所有错误路径闭合 Langfuse span，避免悬挂追踪。

### 5) 观测与验证
- Langfuse span tags：trace_id、user_id、session_id、agent_id、route、memory_mode、server_id、tool_name、status、latency、runtime_config_version。
- 回归集：
  - 正常：订单查询、商品查询各 1 条真实调用；
  - 失败：未绑定工具、服务器 401、超时、服务器不可用；
  - 数据：输出字段完整性校验（status/items/total/last_update、name/price/availability 等）。
