## 1. 规范阶段
- [x] 1.1 草拟 proposal：说明为何需要 mem0 Custom Instructions、范围及与现有记忆模式的关系
- [x] 1.2 编写/更新 `specs/mem0-custom-instructions/spec.md`：默认指令、条件化提取、配置校验与测试要求
- [x] 1.3 `openspec validate add-mem0-ecommerce-custom-instructions --strict`

## 2. 实现阶段
- [x] 2.1 在配置层落地指令文本（采用官方模板），并通过 mem0 `project.update` 写入；提供 `project.get` 校验逻辑
- [x] 2.2 为 mem0 提取加上条件化指令（客服/销售/导购），与 memory graph 的 userId/sessionId 保持一致
- [x] 2.3 提供验证脚本/测试：示例对话验证提取字段、敏感信息排除与失败降级行为
- [ ] 2.4 如有需要，调整文档/运行手册，描述如何修改指令与复用模板
