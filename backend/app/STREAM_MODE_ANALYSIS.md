# stream_mode 参数分析

## 问题背景

当前在 `product_agent` 节点中使用 `llm_tools.astream(prompt)` 时，tool_calls 的参数被分片发送：
- chunk 1: `{'name': 'product_search_mobile', 'args_keys': []}` - 有名称，无参数
- chunk 2: `{'name': '', 'args_keys': ['keyword']}` - 无名称，有参数

这导致需要复杂的合并逻辑，且可能失败。

## stream_mode 参数说明

`stream_mode` 是 **LangGraph graph 级别**的参数，用于控制 graph 的流式输出，**不是 LLM 调用级别**的参数。

### stream_mode 选项

1. **`"updates"`**: 在每个节点执行后发出事件
   - 包含完整的节点状态更新
   - 工具调用时，会包含完整的 tool_calls（名称和参数）

2. **`"messages"`**: 流式传输 LLM 生成的令牌
   - 只传输文本内容
   - 不包含工具调用信息

3. **`"custom"`**: 从工具内部发送自定义数据
   - 允许工具在执行过程中发送特定信息

### 当前代码结构

```python
# 在 product_agent 节点内部
async for chunk in llm_tools.astream(prompt):  # 这是 LangChain LLM 调用
    # 处理 chunks...
```

```python
# 在 graph 级别
result = await graph.ainvoke(state, config=cfg)  # 使用 ainvoke，不是 astream
```

## 问题分析

### 问题1: 节点内部使用 astream

**当前问题**：
- `product_agent` 节点内部使用 `llm_tools.astream(prompt)`
- 这是 LangChain LLM 的流式调用，tool_calls 可能被分片
- `stream_mode` 无法解决这个问题，因为它是 graph 级别的参数

**解决方案**：
- 在节点内部，如果有工具绑定，使用 `invoke` 而不是 `astream`
- `invoke` 会返回完整的 tool_calls（名称和参数都在）

### 问题2: Graph 级别使用 ainvoke

**当前问题**：
- Graph 级别使用 `graph.ainvoke(state, config=cfg)`
- 这是同步调用，不会流式返回

**如果使用 stream_mode**：
- 需要改用 `graph.astream(state, config=cfg, stream_mode="updates")`
- 这样可以流式获取每个节点的更新
- 但不会解决节点内部 LLM 调用的问题

## 推荐方案

### 方案1: 节点内部使用 invoke（推荐）

在 `product_agent` 节点内部，当有工具绑定时，使用 `invoke` 而不是 `astream`：

```python
if tools:
    # 有工具时，使用 invoke 确保 tool_calls 完整
    accumulated_message = await llm_tools.ainvoke(prompt)
else:
    # 无工具时，使用 astream 流式返回文本
    async for chunk in llm_tools.astream(prompt):
        # 处理 chunks...
```

**优点**：
- 简单直接
- tool_calls 保证完整
- 不需要复杂的合并逻辑

**缺点**：
- 有工具时无法流式返回文本（但工具调用时通常不返回文本）

### 方案2: Graph 级别使用 astream + stream_mode

在 graph 级别使用 `astream` 并设置 `stream_mode="updates"`：

```python
async for event in graph.astream(state, config=cfg, stream_mode="updates"):
    # 处理事件...
```

**优点**：
- 可以流式获取每个节点的更新
- 工具调用时，会包含完整的 tool_calls

**缺点**：
- 仍然需要处理节点内部的 LLM 流式调用问题
- 复杂度较高

### 方案3: 组合方案

1. **节点内部**：有工具时使用 `invoke`，无工具时使用 `astream`
2. **Graph 级别**：使用 `astream` + `stream_mode="updates"` 获取节点更新

## 结论

**`stream_mode` 无法直接解决当前问题**，因为：

1. `stream_mode` 是 graph 级别的参数
2. 当前问题在节点内部的 LLM 调用
3. 即使使用 `stream_mode="updates"`，节点内部的 `llm_tools.astream()` 仍然会分片发送 tool_calls

**最佳解决方案**：
- 在 `product_agent` 节点内部，当有工具绑定时，使用 `invoke` 而不是 `astream`
- 这样可以确保 tool_calls 完整，避免合并问题

## 代码修改建议

```python
# 在 product_agent 节点中
if tools:
    # 有工具时，使用 invoke 确保 tool_calls 完整
    logger.info("product_agent: using invoke (tools available)")
    accumulated_message = await llm_tools.ainvoke(prompt)
    tool_calls_detected = bool(getattr(accumulated_message, "tool_calls", None))
else:
    # 无工具时，使用 astream 流式返回文本
    logger.info("product_agent: using stream (no tools)")
    async for chunk in llm_tools.astream(prompt):
        # 处理 chunks...
```

这样既解决了工具调用的问题，又保留了无工具时的流式体验。

