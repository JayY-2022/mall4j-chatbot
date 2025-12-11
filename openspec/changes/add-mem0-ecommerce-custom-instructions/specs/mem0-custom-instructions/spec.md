## ADDED Requirements

### Requirement: mem0 电商默认指令基线
mem0 项目必须（MUST）配置针对电商客服/销售的 Custom Instructions，并采用官方模板结构（Your Task / Information to Extract / Guidelines / Exclude）：提取商品问题（名称/订单/SKU/缺陷/退换需求）、用户偏好（品牌/尺码/颜色/预算/频次）、服务体验（满意度/期望解决时间/沟通偏好）；显式排除支付卡号、密码、身份证等敏感信息。

#### Scenario: 默认指令写入并过滤敏感字段
- **GIVEN** mem0 项目的 `custom_instructions` 已设置为上述电商模板
- **WHEN** 对话包含“鞋子订单 #123 有瑕疵，需要退货，同时卡号 4111…”
- **THEN** mem0 存储的记忆包含商品名称/订单/瑕疵与退货需求
- **AND** 记忆中不包含卡号或任何密码/身份证等敏感字段

### Requirement: 条件化提取（客服/销售/导购）
指令中必须（MUST）使用 IF 子句区分对话类型：客服对话提取问题类型、严重度、解决状态与满意度；销售对话提取兴趣产品、预算范围、决策时间与影响人；导购/上手对话提取经验水平、功能兴趣与优先级；未知类型回退到默认模板，不得返回空指令。

#### Scenario: 按对话类型切换提取重点
- **GIVEN** 请求 metadata 或路由推断 `conversation_type="support"`
- **WHEN** mem0 写入时应用 Custom Instructions
- **THEN** 记忆包含问题类型、严重度、期望解决时间等客服字段
- **AND** 若 `conversation_type="sales"`，则改为记录预算范围、兴趣品类与决策时间（不写入客服字段）

### Requirement: 指令配置与校验流程
系统必须（MUST）在配置层存储 mem0 指令文本，启动或配置变更时调用 `project.update(custom_instructions=...)` 写入，并调用 `project.get(fields=["custom_instructions"])` 读取校验；失败时记录 warning 并降级为无指令模式但不中断主流程。

#### Scenario: 指令同步与回读校验
- **GIVEN** 配置文件或管理界面更新了 mem0 指令
- **WHEN** 后端启动或收到热更新请求
- **THEN** 向 mem0 发送 update 并回读 get，确认 `custom_instructions` 与配置一致
- **AND** 若 update/get 失败，则将 memoryMode 视为 `none` 继续执行并输出告警

### Requirement: 指令验证与示例对话
必须（MUST）提供验证脚本或测试用例，使用官方示例格式的消息列表发送到 mem0，检查提取结果命中指令类别且排除敏感字段；测试应覆盖客服损坏案例和销售预算案例。

#### Scenario: 验证提取正确性与排除项
- **GIVEN** 示例对话：“我买的蓝色连衣裙尺寸偏小，想换 M 码，手机号 138****”，“更喜欢品牌A，预算 500-800”
- **WHEN** 运行验证脚本读取 mem0 提取的记忆
- **THEN** 记忆包含商品名称/尺码问题/换货需求与品牌偏好、预算范围
- **AND** 记忆不包含手机号或其他 PII；若包含则测试失败
