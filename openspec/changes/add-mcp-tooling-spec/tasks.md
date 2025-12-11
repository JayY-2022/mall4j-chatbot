## 1. 规范
- [x] 1.1 草拟 proposal（MCP 工具接入范围与影响）
- [x] 1.2 编写 mcp-tooling 能力增量规范（ADDED Requirements + 场景）
- [x] 1.3 通过 `openspec validate add-mcp-tooling-spec --strict`

## 2. 设计
- [x] 2.1 SSE 建链/多服务器/工具节点适配设计并落地 design.md

## 3. 实现
- [ ] 3.1 后端：MCP 服务器注册/CRUD、SSE 握手与工具发现缓存、健康检查与退避重连
- [ ] 3.2 后端：工具目录持久化与按 agent_id/api_key 的允许列表绑定，未绑定调用返回 403
- [ ] 3.3 LangGraph：MCP 工具节点适配（绑定解析、schema 校验、超时/错误结构化返回、追踪）
- [ ] 3.4 多服务器隔离：按 server_id 解析重名工具，故障不影响其他服务器；追踪区分服务器
- [ ] 3.5 验证：在真实 MCP 服务器上做端到端测试（含超时/断线/未绑定场景）并更新 openspec validate 状态
