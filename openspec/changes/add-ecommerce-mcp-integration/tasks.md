## 1. 规范与设计
- [ ] 1.1 对齐 `mcp-tooling` 与 `commerce-tooling` 现有需求，补充商城 MCP 集成差异与依赖
- [ ] 1.2 完成 LangGraph 接入方案（启动时工具发现、节点绑定、降级），更新 design.md
- [ ] 1.3 通过 `openspec validate add-ecommerce-mcp-integration --strict`

## 2. 后端集成
- [ ] 2.1 配置与注册商城 MCP 服务器（SSE/认证/健康检查），提供持久化/管理入口
- [ ] 2.2 LangGraph 工具节点适配：按 agent/session 解析绑定调用真实 MCP 工具，程序启动或首次运行时加载工具列表，加入输入/输出校验与超时降级
- [ ] 2.3 数据契约与落库：订单/商品工具输出写入 trace/消息上下文，屏蔽敏感信息
- [ ] 2.4 观测与测试：Langfuse 覆盖工具调用/错误；端到端验证未绑定/超时/服务器不可用的降级路径（无 mock 回退），更新任务状态
