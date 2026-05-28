# P3 + P4 · 质量门控：结构性验收 & 语义收敛终止

**优先级**：中高（第二批）  
**改动量**：中（约 70-80 行 + 新提示词）  
**风险**：中

> P3 和 P4 同属"质量门控"机制，可合并在同一个 `VALIDATE` 状态中实现，
> 也可以分两次独立开发。本文档提供两种方案的详细设计。

---

## P3 · DRAFT 后结构性验收（VALIDATE 状态）

### 问题

Writer 一次性生成初稿后直接进入 DEBATE，无任何校验。
若初稿遗漏了提案核心论点，后续辩论都在错误基础上进行，导致大量无效迭代。

### 方案

在 `DRAFT → DEBATE` 之间插入 `VALIDATE` 状态：

1. 由 Critic A 对初稿做一次"结构性检查"
2. 检查项：是否覆盖了提案 A/B 的核心要点、章节结构是否完整
3. 末尾输出结构化字段：`[验收: 通过]` 或 `[验收: 不通过] 原因：...`
4. Orchestrator 解析该字段：
   - **通过** → 进入 DEBATE
   - **不通过** → Writer 重写（限 1 次，避免死循环），重写后强制进入 DEBATE

更新后的状态机片段：

```
DRAFT → VALIDATE ─通过──────────────→ DEBATE
                 └─不通过（首次）──→ DRAFT（重写）→ VALIDATE（二次，强制通过）→ DEBATE
```

### 涉及文件

**`novaforge/core/orchestrator.py`**：
- `WorkflowState` 枚举新增 `VALIDATE`
- 新增 `_handle_validate()` 方法
- `_handle_draft()` 末尾状态改为 `VALIDATE`（而非 `DEBATE`）
- 引入 `_validate_retry_count: int` 实例变量，上限为 1

```python
def _handle_validate(self) -> None:
    result = self._run_agent_with_display(
        slot=AgentSlot.CRITIC_A,
        extra_instruction=render(stages.validate.instruction, ...),
        tag="validate",
    )
    if "[验收: 通过]" in result or self._validate_retry_count >= 1:
        self.state = WorkflowState.DEBATE
    else:
        self._validate_retry_count += 1
        self.state = WorkflowState.DRAFT  # 触发 Writer 重写
```

**工作流 JSON**：新增 `stages.validate.instruction`。

---

## P4 · 语义收敛提前终止

### 问题

终止条件为 `round_count >= max_rounds`，纯机械计数。
若辩论已收敛（Critic 无新意见），仍会继续循环，浪费 LLM 调用次数。

### 方案（结构化标记，零额外 LLM 调用）

1. 要求 Critic **每次发言末尾**附上收敛标记：`[收敛: 是]` 或 `[收敛: 否]`
   （写入 Critic 系统提示词约束，不改代码）
2. Orchestrator 在 `_handle_rewrite()` 之后检查本轮所有 Critic 发言：
   - 取当前 `round_count` 对应的所有 `tag="debate"` 消息
   - 若**全部**包含 `[收敛: 是]` → 提前进入 `DONE`
   - 否则继续循环，直到 `max_rounds`
3. `max_rounds` 保留为硬上限兜底
4. 加容错：若 Critic 未输出标记，视为 `[收敛: 否]`（不影响正常循环）

### 涉及文件

**`novaforge/core/orchestrator.py`** — `_handle_rewrite()` 末尾增加：

```python
def _is_debate_converged(self) -> bool:
    """检查本轮辩论是否收敛（所有 Critic 发言均标记 [收敛: 是]）。"""
    current_round_debates = [
        m for m in self.blackboard.get_messages_by_tag("debate")
        if m.round_number == self.blackboard.round_count - 1
    ]
    if not current_round_debates:
        return False
    return all("[收敛: 是]" in m.content for m in current_round_debates)
```

**`novaforge/roles/prompts.py`** — Critic A/B 系统提示词尾部加入：

```
每次发言结束时，在最后一行输出以下标记之一（必须严格遵守格式）：
[收敛: 是] —— 若你认为当前草稿已无需进一步改进
[收敛: 否] —— 若你认为仍有重要改进点未解决
```

**`novaforge/core/blackboard.py`** — 可选，新增辅助方法：

```python
def get_messages_by_tag_and_round(self, tag: str, round_number: int) -> list[Message]:
    return [m for m in self.history if m.tag == tag and m.round_number == round_number]
```

---

## 合并实施建议

P3 和 P4 可以在同一个开发周期内完成：
- P3 的 `VALIDATE` 状态和 P4 的收敛检测逻辑**互相独立**，不存在依赖
- 建议先实现 P4（改动更小，只改 `_handle_rewrite` 和提示词），再实现 P3（需新增状态）

---

## 验收标准

**P3**：
- 初稿通过验收时，直接进入 DEBATE（不额外调用 Writer）
- 初稿不通过验收时，Writer 被调用一次重写，之后强制进入 DEBATE
- 不通过次数上限为 1，不存在死循环

**P4**：
- 当所有 Critic 发言包含 `[收敛: 是]` 时，流程提前终止（`round_count < max_rounds`）
- 当 Critic 未输出标记时，不报错，视为未收敛继续循环
- `max_rounds` 硬上限始终有效
