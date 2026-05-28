# NovaForge 工作流改进计划 · 总览

> 基于当前 v2.0 工作流（PROPOSAL → REVIEW → DRAFT → [DEBATE → REWRITE] × N → DONE）的优化方向。
> 按改动成本与质量收益综合排序，编号即优先级顺序。

---

## 改进点汇总

| 编号 | 改进点 | 改动量 | 风险 | 所在文件 |
|------|--------|--------|------|---------|
| P1 | 按阶段过滤历史注入 | 极小 | 极低 | `01_history_filter.md` |
| P2 | Critic A/B 差异化批评角色 | 小 | 低 | `02_critic_roles.md` |
| P3 | DRAFT 后结构性验收（VALIDATE 状态） | 中 | 中 | `03_validate_and_converge.md` |
| P4 | 语义收敛提前终止 | 中 | 中 | `03_validate_and_converge.md` |
| P5 | Proposer 互评轮（差异化补充） | 中 | 低 | `04_proposer_and_evaluator.md` |
| P6 | 独立元评审 Evaluator 角色 | 大 | 中 | `04_proposer_and_evaluator.md` |

---

## 实施路线图

```
第一批（低风险，快速见效）
  P1 · 历史过滤          → 单文件小改，立即可做
  P2 · 差异化批评角色    → 主要是提示词工程，无架构变动

第二批（中等改动，状态机扩展）
  P3 · VALIDATE 验收状态 ┐  可合并设计为单个状态处理两件事
  P4 · 收敛提前终止      ┘
  P5 · Proposer 互评轮   → 独立改动，可与 P3/P4 并行

第三批（架构扩展）
  P6 · 独立 Evaluator    → 在前两批稳定后实施
```

---

## 关键设计决策记录

| 决策点 | 选择 | 理由 |
|--------|------|------|
| 收敛判断方式 | 结构化标记（`[收敛: 是/否]`） | 零额外 LLM 调用，逻辑简单，需加容错 |
| P3/P4 是否合并为单一状态 | 待定 | 合并减少状态数，但职责略混；分开更清晰 |
| Evaluator 角色归属 | 建议复用 `Role.CRITIC`，新增 `AgentSlot.EVALUATOR` | 避免修改 Role 枚举影响现有消息检索逻辑 |

---

## 最终目标状态机

```
PROPOSAL ──[互评补充]──→ REVIEW → DRAFT → VALIDATE ─通过──→ DEBATE
    (P5)                                    (P3)    └─不通过→ DRAFT(重写)
                                              ↓
                                           REWRITE ──[收敛检测]──→ EVALUATE → DONE
                                              ↑         (P4)          (P6)
                                              └──────────────────────────(未收敛且未达上限)
```
