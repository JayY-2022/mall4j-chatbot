## ADDED Requirements
### Requirement: External ecommerce API contract
系统必须（MUST）暴露供外部电商系统调用的规范化 API（鉴权、错误码、版本约束），与前端接口解耦。

#### Scenario: External chat invocation
- **GIVEN** 外部电商系统携带有效凭证调用后端聊天 API
- **AND** 指定用户标识、会话标识、可选记忆模式
- **WHEN** API 返回流式或分段响应
- **THEN** 响应遵循约定的格式与错误码
- **AND** 请求与响应均可在 Langfuse 追踪中关联到该外部调用
