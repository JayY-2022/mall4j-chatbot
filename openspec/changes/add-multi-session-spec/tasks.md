## 1. 规范
- [x] 草拟 proposal
- [x] 编写能力增量规范（chat-session-management）
- [x] 设计说明（design.md）
- [x] 通过 `openspec validate add-multi-session-spec --strict`

## 2. 实现
- [x] 后端会话/消息持久化与接口（已调整 NoMemory 分支也写入消息）
- [x] 前端新建会话/历史列表与 user/session 绑定
- [x] 外部 API Key 鉴权模型（Bearer/X-API-Key）与会话作用域集成

## 3. 验证
- [x] 实现完成后更新任务状态
