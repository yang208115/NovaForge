# P1 · 按阶段过滤历史注入

**优先级**：最高  
**改动量**：极小（约 10 行）  
**风险**：极低

---

## 问题

`BaseAgent.build_messages()` 每次注入最近 10 条历史，不区分阶段标签。
REWRITE 阶段的 Writer 可能收到 PROPOSAL 阶段的旧提案消息，造成注意力干扰，降低修稿质量。

---

## 方案

给 `build_messages()` 增加可选参数 `history_tags: list[str] | None`：
- 传入时，从 `blackboard.history` 中**只取匹配标签**的消息，再取最近 `limit` 条
- 不传入时，行为与现在相同（向后兼容）

各阶段建议注入的历史标签：

| 调用方 | 建议 `history_tags` |
|--------|-------------------|
| REVIEW 阶段的 Critic | `["proposal", "review"]` |
| DRAFT 阶段的 Writer | `["proposal", "review"]` |
| DEBATE 阶段的 Critic | `["debate"]` |
| REWRITE 阶段的 Writer | `["debate"]` |

---

## 涉及文件

### `novaforge/core/agent.py`

`build_messages()` 签名变更：

```python
def build_messages(
    self,
    blackboard: Blackboard,
    extra_instruction: str = "",
    history_tags: list[str] | None = None,   # 新增
) -> list[dict[str, str]]:
```

历史注入逻辑变更（替换现有 `get_history_for_llm` 调用部分）：

```python
if history_tags is not None:
    filtered = [m for m in blackboard.history if m.tag in history_tags]
    recent = filtered[-limit:]
else:
    recent = blackboard.history[-limit:]
# 然后按现有格式化逻辑处理 recent
```

### `novaforge/core/orchestrator.py`

`_run_agent_with_display()` 增加 `history_tags` 透传参数，
各 `_handle_*` 方法按阶段传入对应标签。

---

## 验收标准

- `pytest tests/test_agent.py` 中新增用例：传入 `history_tags=["debate"]` 时，
  只返回带该标签的历史消息
- 不传 `history_tags` 时，行为与原来完全一致（不破坏现有测试）
