## 1. 规范
- [x] 1.1 草拟 proposal（agent-flow 目标/范围/影响）
- [x] 1.2 设计说明：图阶段、状态字段、失败回退与会话/记忆协同
- [x] 1.3 编写 agent-flow 能力增量规范（ADDED Requirements + 场景）
- [x] 1.4 通过 `openspec validate add-agent-flow-spec --strict`

## 2. 设计
- [x] 2.1 完善设计：state 模型、路由策略、工具节点协同、流式事件契约、失败降级

## 3. 实现
- [x] 3.1 Graph 入口：标准化 state（user/session/agent/memory/trace/runtime_config/message），缺省值落地
- [x] 3.2 路由节点：置信度/规则驱动分支，无法判定时澄清并记录决策到 trace
- [x] 3.3 Agent 节点：模型覆盖、记忆加载（memory_mode!=none 时取最近 N 条）、提示版本记录
- [ ] 3.4 工具节点：接入 mcp-tooling 适配（绑定解析、schema 校验、超时/错误结构化返回、追踪）
- [x] 3.5 流式/落库：start/delta/end/error 事件序列，end 时落库助手消息并闭合 trace，error 也要闭合
- [ ] 3.6 观测与验证：Langfuse 追踪覆盖（路由/Agent/工具/流式事件），端到端测试包含澄清/超时/未绑定场景；更新任务状态
