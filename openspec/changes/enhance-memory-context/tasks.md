## 1. 规范
- [x] 草拟 proposal
- [x] 编写规范增量（chat-session-management）
- [x] `openspec validate enhance-memory-context --strict`

## 2. 实现
- [x] 后端 Memory 模式加载历史上下文（最近 N 条，可配置），NoMemory 不加载
- [x] 会话摘要生成/存储（sessions.summary），列表/API 返回摘要
- [x] 会话删除：DELETE 接口、归属校验、消息同步删除/软删、列表过滤
- [x] 前端摘要展示与会话删除入口
- [ ] 可选：配置项（历史条数/时间窗、摘要触发阈值）

## 3. 验证
- [ ] 更新任务状态
