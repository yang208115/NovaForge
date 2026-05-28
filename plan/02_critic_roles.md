# P2 · Critic A/B 差异化批评角色

**优先级**：高  
**改动量**：小（约 20-30 行 + 提示词调整）  
**风险**：低

---

## 问题

两位 Critic 收到**相同的系统提示词和相同的指令**，容易重复批评同一问题，
浪费 token，降低辩论信息密度。Writer 收到的意见同质化，修稿提升有限。

---

## 方案

### 1. 差异化系统提示词

在工作流 JSON 中，为 Critic A/B 配置不同的侧重点：

| 角色 | 批评维度 |
|------|---------|
| **Critic A** | 逻辑严谨性：论点是否自洽、论据是否充分、结构是否清晰 |
| **Critic B** | 市场可行性：假设是否现实、竞争分析是否到位、执行路径是否可行 |

双方互相能看到对方的意见（通过黑板历史），形成真正的"立体批评"。

### 2. `_run_abab_loop()` 支持 per-slot 指令

当前实现中，所有 slot 共用同一个渲染后的 `instruction`。
改为支持传入 `slot_instructions: dict[AgentSlot, str] | str`：
- 传入 `str`（兼容旧接口）：所有 slot 共用
- 传入 `dict`：各 slot 使用自己的指令

```python
def _run_abab_loop(
    self,
    slots: list[AgentSlot],
    rounds: int,
    template: str | dict[AgentSlot, str],   # 改动点
    tag: str,
    **render_kwargs: str,
) -> None:
```

---

## 涉及文件

### `novaforge/core/orchestrator.py`

`_run_abab_loop()` 内部渲染逻辑：

```python
for _ in range(rounds):
    for slot in slots:
        if isinstance(template, dict):
            tmpl = template.get(slot, "")
        else:
            tmpl = template
        instruction = render(tmpl, **render_kwargs)
        self._run_agent_with_display(slot=slot, extra_instruction=instruction, tag=tag)
```

### `novaforge/roles/prompts.py`

Critic A 的 `system_prompt` 末尾加入侧重说明：

```
你的批评侧重于【逻辑严谨性】：
- 论点是否自洽，是否存在前后矛盾
- 论据是否充分，数据或案例是否可信
- 文档结构是否清晰，论证链条是否完整
```

Critic B 的 `system_prompt` 末尾加入侧重说明：

```
你的批评侧重于【市场可行性】：
- 市场假设是否符合现实，竞争格局分析是否到位
- 商业模式是否可持续，收入预测是否合理
- 执行路径是否具体，资源与时间线是否可行
```

### 工作流 JSON

`review.instruction` 和 `debate.instruction` 可拆分为 `_a` / `_b` 两个字段，
分别在指令中强调各自的批评角度。

---

## 验收标准

- REVIEW 和 DEBATE 阶段，Critic A/B 的发言在批评维度上有明显差异
- `_run_abab_loop()` 传入 `str` 时行为与改前相同（不破坏现有测试）
- `_run_abab_loop()` 传入 `dict` 时，各 slot 收到不同指令（新增测试用例验证）
