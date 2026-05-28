# P5 + P6 · 提案互评 & 元评审 Evaluator

**优先级**：P5 中（第二批）/ P6 低（第三批）  
**改动量**：P5 中（约 25 行）/ P6 大（约 80-100 行）  
**风险**：P5 低 / P6 中

---

## P5 · Proposer 互评轮（差异化补充）

### 问题

Proposer A/B 完全独立提案，两份方案可能**高度重叠**，或**方向过于发散**，
Writer 综合难度大，也无法利用两份提案之间的对比张力产生更有价值的洞察。

### 方案

在 PROPOSAL 阶段末尾增加"互看补充"步骤（**不新增状态，无架构变动**）：

1. Proposer A 阅读提案 B，提出**差异化补充**或明确自身核心优势
2. Proposer B 阅读提案 A，同理
3. 补充内容以 `tag="proposal_supplement"` 写入黑板
4. REVIEW 和 DRAFT 阶段读取历史时，同时包含 `"proposal_supplement"` 标签

调用顺序：

```
Proposer A 提案 → Proposer B 提案 → Proposer A 补充（看了 B） → Proposer B 补充（看了 A）
```

### 涉及文件

**`novaforge/core/orchestrator.py`** — `_handle_proposal()` 末尾新增：

```python
# Proposer A 看到 B 的提案后做差异化补充
self._run_agent_with_display(
    slot=AgentSlot.PROPOSER_A,
    extra_instruction=render(
        stages.proposal.supplement_a_instruction,
        topic=topic,
        doc_type=doc_type,
        proposal_b=proposal_b,
    ),
    tag="proposal_supplement",
)

# Proposer B 看到 A 的提案后做差异化补充
self._run_agent_with_display(
    slot=AgentSlot.PROPOSER_B,
    extra_instruction=render(
        stages.proposal.supplement_b_instruction,
        topic=topic,
        doc_type=doc_type,
        proposal_a=proposal_a,
    ),
    tag="proposal_supplement",
)
```

**工作流 JSON** — 新增两条指令模板：

```json
"proposal": {
  "proposer_a_instruction": "...",
  "proposer_b_instruction": "...",
  "supplement_a_instruction": "你已提交了自己的提案。现在请阅读对方提案 B：\n\n{proposal_b}\n\n请指出你的提案与对方的核心差异，并补充说明你方案的独特优势。",
  "supplement_b_instruction": "你已提交了自己的提案。现在请阅读对方提案 A：\n\n{proposal_a}\n\n请指出你的提案与对方的核心差异，并补充说明你方案的独特优势。"
}
```

### 风险控制

- 互评步骤失败时，不影响主流程（`proposal_supplement` 为可选补充信息）
- REVIEW/DRAFT 阶段读取 `proposal_supplement` 时，若为空则忽略

---

## P6 · 独立元评审 Evaluator 角色

### 问题

整个流程没有对最终文档做**整体质量把关**，`DONE` 即直接输出。
缺乏客观评分依据，用户无法判断本次生成质量，也无法对比不同参数配置的效果。

### 方案

在 DONE 之前加 `EVALUATE` 状态，引入新角色 `AgentSlot.EVALUATOR`：

1. 对最终草稿从多维度打分（逻辑完整性、市场可行性、文档质量各 1-10 分）
2. 输出结构化评分报告，**写入日志**（不影响主文档输出）
3. 可选触发：若综合评分 < 阈值（如 6 分），触发额外 1 轮 REWRITE，之后强制 DONE

更新后状态机末端：

```
REWRITE → EVALUATE ─评分 ≥ 阈值──→ DONE
                   └─评分 < 阈值──→ REWRITE（额外 1 次，然后强制 DONE）
```

评分报告格式（结构化输出，便于日志解析）：

```
[评分报告]
逻辑完整性: 8/10
市场可行性: 7/10
文档质量: 9/10
综合评分: 8/10
[通过]
主要优点：...
改进建议：...
```

### 涉及文件

**`novaforge/core/slots.py`**：

```python
class AgentSlot(Enum):
    ...
    EVALUATOR = "evaluator"

SLOT_TO_ROLE[AgentSlot.EVALUATOR] = Role.CRITIC  # 复用 CRITIC 角色分类
```

**`novaforge/core/orchestrator.py`**：
- `WorkflowState` 新增 `EVALUATE`
- 新增 `_handle_evaluate()` 方法
- `_handle_rewrite()` 达到上限时，状态改为 `EVALUATE`（而非 `DONE`）
- 引入 `_eval_retry_count: int` 实例变量，上限为 1

**`novaforge/roles/prompts.py`**：
- 注册 `AgentSlot.EVALUATOR` 的 `AgentConfig`（颜色、名称、系统提示词）

**`novaforge/utils/logger.py`**：
- `export_summary()` 中新增评分报告段落解析与导出

**工作流 JSON**：新增 `stages.evaluate.instruction`。

### 评分阈值配置

建议将阈值暴露为 `Blackboard` 或 `WorkflowDefinition` 的可配置参数，
默认值 6（满分 10），用户可在 `run.py` 初始化时自定义。

### 风险控制

- 若模型未按格式输出评分，视为"通过"（不触发额外重写），并在日志记录警告
- 额外重写次数上限为 1，不存在无限循环

---

## 优先级说明

- **P5** 改动量小、风险低，与 P3/P4 无依赖，可并行开发
- **P6** 依赖 P3/P4 完成后（状态机已扩展），在系统稳定后再实施
- P5 完成后，P6 的 Evaluator 可直接复用 P5 补充的提案信息作为评分参考依据

---

## 验收标准

**P5**：
- PROPOSAL 阶段产生 4 条消息（2 提案 + 2 补充），补充消息 `tag="proposal_supplement"`
- 补充内容中体现与对方提案的差异性（人工检查）
- 若互评步骤抛出异常，主流程不中断

**P6**：
- EVALUATE 阶段产生 1 条结构化评分消息
- 评分报告正确写入 `debate_summary.md`
- 评分 ≥ 阈值时不触发额外重写
- 评分 < 阈值时额外重写一次后强制 DONE（不循环）
- 模型未按格式输出时，不报错，视为通过
