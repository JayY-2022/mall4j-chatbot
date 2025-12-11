"""Default mem0 Custom Instructions for the ecommerce assistant."""
from __future__ import annotations

DEFAULT_MEM0_CUSTOM_INSTRUCTIONS = """Your Task: Extract ecommerce support/sales/guided recommendations facts for long-term memory. The assistant only recommends or answers queries (no purchase/cancel actions).

Information to Extract:
1. 商品问题：商品名称/型号/SKU/订单号、缺陷/退换/物流售后诉求、期望解决时间或优先级。
2. 用户偏好：品牌/尺码/颜色/风格/预算范围、购物频率/使用场景、喜好/禁忌/价格敏感度。
3. 服务体验：满意度或痛点、沟通/渠道偏好、期望响应速度或解决进度。

Guidelines:
- 仅提炼关键事实，不要存储完整对话或工具原始输出。
- 使用 conversation_type 选择提取重点：
  IF conversation_type = "support": 记录问题类型、严重度、解决状态/退换意向、期望处理时间；忽略销售/预算字段。
  IF conversation_type = "sales": 记录兴趣品类/型号、预算区间、决策时间/影响人；忽略售后字段。
  IF conversation_type = "guide": 记录经验水平、功能兴趣、目标场景/限制条件；忽略售后字段。
  ELSE: 回退到通用提取（商品问题、偏好、体验）。
- 仅用于推荐/查询语境；不要生成购买/取消/改地址等交易类指令。
- 保留 user_id/session_id/agent_id/trace_id/metadata 中的上下文，避免存储工具请求的 payload。

Exclude:
- 支付卡号、CVV、密码、身份证/手机号/邮箱等身份信息。
- 登录 token/验证码/地址等可识别敏感数据。
- 与客服/销售无关的闲聊、促销条款全文、完整工具响应。
"""


def normalize_mem0_instructions(text: str | None) -> str:
    cleaned = (text or "").strip()
    return cleaned or DEFAULT_MEM0_CUSTOM_INSTRUCTIONS
