# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概览

NovaForge 是一个**多智能体协作与建设性辩论** CLI 应用，通过 OpenAI API 驱动多角色智能体进行结构化辩论，生成高质量文档（商业计划书、市场分析等）。

**核心特性**：
- 五角色智能体系统（Proposer A/B, Critic A/B, Writer），通过 `AgentSlot` 区分实例
- 有限状态机驱动的双提案+交叉审查+辩论工作流（v2.0）
- 共享黑板模式存储全局状态与消息历史，`sender` 字段区分同角色多实例
- Rich CLI 界面和结构化日志记录

## 快速命令

### 环境配置
```bash
# 安装依赖（包括开发工具）
pip install -e ".[dev]"

# 配置环境变量
cp .env.example .env
# 编辑 .env，填入 OPENAI_API_KEY
```

### 运行应用
```bash
# 启动多智能体辩论工作流
python run.py
```

### 代码检查
```bash
# 运行 ruff 检查（导入排序 + 代码规范）
ruff check novaforge --fix

# 运行 mypy 类型检查
mypy novaforge
```

### 测试
```bash
# 运行所有测试（含覆盖率报告）
pytest

# 运行单个测试文件
pytest tests/test_blackboard.py

# 运行单个测试用例
pytest tests/test_blackboard.py::test_add_message

# 显示覆盖率明细
pytest --cov=novaforge --cov-report=term-missing
```

## 架构设计

### 核心流程架构

```
run.py (入口)
  ↓
main() - 组装所有组件
  ├→ OpenAI client（依赖注入）
  ├→ Blackboard（共享状态）
  ├→ Orchestrator（FSM 编排）
  └→ BaseAgent × N（多角色代理）
```

### 工作流状态机（FSM）v2.0

```
PROPOSAL (双提案者 A/B 各自独立提案)
  ↓
REVIEW (双审查者 A/B 交叉审查两份提案，ABAB 循环 review_rounds 次)
  ↓
DRAFT (Writer 综合提案+审查意见撰写初稿，round_count +1)
  ↓
DEBATE ←─────────────────────────────┐
  (双审查者 A/B 交叉辩论当前草稿，           │
   ABAB 循环 debate_rounds 次)           │
  ↓                                      │
REWRITE (Writer 根据辩论意见修稿，         │
   round_count +1)                        │
  │  未达 max_rounds ──────────────────────┘
  │  已达 max_rounds
  ↓
DONE (完成)
```

**状态定义位置**: `novaforge/core/orchestrator.py::WorkflowState`

**关键辅助方法**（`Orchestrator`）:
- `_get_proposal_texts()` — 从黑板提取提案 A/B 截断文本
- `_run_abab_loop()` — 通用 ABAB 交叉循环（REVIEW/DEBATE 共用）

### 关键组件

#### 1. Blackboard (共享状态层)
**文件**: `novaforge/core/blackboard.py`

**职责**:
- 管理全局消息历史（不可变 Message 对象）
- 维护当前草稿和修订
- 跟踪辩论轮次和最大轮数
- 生成上下文摘要供 LLM 调用

**核心数据结构**:
```python
Message: 不可变消息记录（role, content, timestamp, round_number, tag, sender）
Blackboard: history, current_draft, round_count, max_rounds, review_rounds, debate_rounds
Role: 枚举（SYSTEM, PROPOSER, CRITIC, WRITER）  # 语义分类，不区分 A/B
```

**常用方法**:
- `add_message(role, content, tag, sender)` - 记录消息，sender 区分同角色多实例
- `update_draft()` - 更新当前草稿
- `increment_round()` - 递增轮次
- `get_history_for_llm()` - 格式化历史为 LLM API 格式（最多 10 条 × 500 字）
- `get_messages_by_tag()` / `get_messages_by_sender()` - 筛选消息
- `context_summary` - 生成上下文摘要（不含草稿，避免双重注入）

#### 2. Orchestrator (FSM 主循环)
**文件**: `novaforge/core/orchestrator.py`

**职责**:
- 驱动状态机主循环（5 个状态 + DONE）
- 按阶段协调不同 AgentSlot 的执行
- 管理黑板和 UI 更新

**调用链**:
1. `Orchestrator.run_workflow()` 启动状态机
2. 每个状态调用 `_handle_*()` 方法
3. `_handle_review/debate` 委托给 `_run_abab_loop()` 执行 ABAB 循环
4. Agent 返回输出，Orchestrator 更新黑板
5. 状态机推进到下一阶段

#### 3. BaseAgent (通用智能体)
**文件**: `novaforge/core/agent.py`

**架构特点**: 单一基类 + 配置驱动，不创建子类
- 角色差异完全由 `AgentConfig.system_prompt` 决定
- 通过依赖注入 (DI) 获得 OpenAI client 和配置

**消息注入顺序** (`build_messages`):
1. System message: 角色系统提示
2. Context: `blackboard.context_summary`（主题、轮次，不含草稿）
3. Draft: 完整草稿（最多 3000 字，单独注入，不与 context 重复）
4. History: 近期消息历史（最多 10 条 × 500 字）
5. Instruction: 本轮额外指令（含渲染后的提案/审查引用）

#### 4. AgentSlot & Roles & Prompts
**文件**: `novaforge/core/slots.py`, `novaforge/roles/prompts.py`

**AgentSlot**（`slots.py`）:
- 五个实例标识枚举：`PROPOSER_A/B`, `CRITIC_A/B`, `WRITER`
- `SLOT_TO_ROLE` 映射：AgentSlot → Role（两个 Proposer 都映射到 `Role.PROPOSER`）

**AgentConfig**（`prompts.py`）:
- `create_agent_configs(workflow)` 工厂函数，按 AgentSlot 生成五份配置
- UI 展示（颜色、名称）与角色提示词均由此模块集中管理

**扩展方式**: 修改 JSON 工作流的 `roles.*.system_prompt` 即可调整角色行为，无需改代码

#### 5. Utilities
**文件**: `novaforge/utils/`
- `cli_ui.py`: Rich 相关的 CLI 展示（进度条、颜色输出等）
- `logger.py`: 日志导出（JSON 日志、Markdown 辩论过程、摘要生成）

## 开发指南

### 添加新的 Agent 角色

1. **在 `novaforge/core/slots.py` 中添加新 AgentSlot**:
   ```python
   class AgentSlot(Enum):
       FACT_CHECKER = "fact_checker"  # 新角色
   SLOT_TO_ROLE[AgentSlot.FACT_CHECKER] = Role.CRITIC
   ```

2. **在 JSON 工作流中添加角色配置**（`roles.fact_checker.system_prompt`）并更新 `_ROLE_KEYS`。

3. **在 `novaforge/roles/prompts.py`** 中注册颜色/名称，并在 `create_agent_configs()` 中加入映射。

4. **在 `novaforge/core/orchestrator.py`** 中按需新增状态或扩展现有 ABAB 循环的 `slots` 列表。

### 修改工作流

**编排器文件**: `novaforge/core/orchestrator.py::run_workflow()`

**当前流程**（v2.0）:
1. PROPOSAL：双提案者各自生成提案
2. REVIEW：双审查者 ABAB 交叉审查（`review_rounds` 轮）
3. DRAFT：Writer 综合所有内容生成初稿
4. DEBATE → REWRITE 循环（`max_rounds` 次）：双审查者辩论 + Writer 修稿

**常见调整**:
- 修改轮次：`Blackboard.max_rounds` / `review_rounds` / `debate_rounds`
- 调整 ABAB 参与者：在 `_handle_review/debate` 中修改 `slots` 列表
- 新增阶段：在 `WorkflowState` 中添加枚举值，在 `run_workflow()` 的 match 中添加分支

### 测试策略

**当前状态**: `tests/` 目录已有工作流验证和工作流生成器测试

**建议补充**:
```
tests/
  ├── test_blackboard.py       # Blackboard 数据结构和方法
  ├── test_agent.py            # BaseAgent 消息构造（build_messages 层）
  ├── test_orchestrator.py     # 工作流状态机状态转移
  └── conftest.py              # pytest fixtures (mock OpenAI client 等)
```

**编写测试时**:
- Mock `OpenAI.chat.completions.create()` 返回预设响应
- 测试 `build_messages()` 中草稿/历史注入顺序
- 验证 `_run_abab_loop()` 调用次数（`rounds × len(slots)` 次）
- 测试 `has_reached_max_rounds` 边界条件

### 代码风格与约定

**Linting**:
- Ruff 自动格式化: `ruff check --fix`
- 导入排序启用（`extend-select = ["I"]`）
- 行长限制 100 字符

**类型检查**:
- 启用 mypy（`disallow_untyped_defs = false` 当前不强制，但建议逐步补充）
- 使用 `from __future__ import annotations` 支持前向引用

**命名约定**:
- 类: PascalCase (`BaseAgent`, `Orchestrator`)
- 方法/函数: snake_case (`add_message`, `build_messages`)
- 常量: UPPER_SNAKE_CASE
- 枚举: PascalCase，值为 lowercase (`Role.PROPOSER`, `WorkflowState.PROPOSAL`)

**中文注释**: 所有文档字符串、函数说明使用中文

## 关键文件路径参考

| 功能 | 文件 |
|------|------|
| 入口点 | `run.py` |
| 共享状态管理 | `novaforge/core/blackboard.py` |
| AgentSlot 实例枚举 | `novaforge/core/slots.py` |
| 工作流编排 | `novaforge/core/orchestrator.py` |
| 智能体基类 | `novaforge/core/agent.py` |
| 角色提示配置 | `novaforge/roles/prompts.py` |
| CLI 界面 | `novaforge/utils/cli_ui.py` |
| 日志导出 | `novaforge/utils/logger.py` |
| 环境配置 | `.env` (基于 `.env.example`) |

## 依赖关系

**核心依赖**:
- `openai>=2.0.0`: OpenAI API SDK
- `python-dotenv>=1.0.0`: 环境变量加载
- `rich>=13.0.0`: CLI 美化和输出

**开发依赖**:
- `pytest>=7.0.0`: 测试框架
- `pytest-cov>=4.0.0`: 覆盖率报告
- `ruff>=0.1.0`: 代码检查与格式化
- `mypy>=1.0.0`: 静态类型检查

## 常见任务

### 本地调试

1. **启用 DEBUG 输出**:
   ```python
   # 在 orchestrator.py 或 agent.py 中添加日志
   import logging
   logging.basicConfig(level=logging.DEBUG)
   ```

2. **查看黑板状态**:
   ```python
   print(blackboard.context_summary)
   print(f"消息历史: {len(blackboard.history)} 条")
   ```

3. **模拟 API 调用**:
   - 使用 `unittest.mock.patch()` 或 pytest fixtures
   - Mock `OpenAI.chat.completions.create()` 返回预设响应

### 性能优化方向

- **消息历史截断**: `Blackboard.get_history_for_llm()` 已实现最多 10 条消息 + 500 字符截断
- **批次调用**: 可考虑并行调用多个 Agent（当前串行）
- **Token 统计**: 在 logger.py 中记录 API 调用的 token 消耗

### 扩展日志导出

**当前导出**:
- `debate_log.json`: 完整消息历史
- `debate_process.md`: Markdown 格式的辩论过程
- `debate_summary.md`: 执行摘要
- `output_plan.md`: 最终生成的商业计划书

**新增导出格式**: 在 `novaforge/utils/logger.py` 中添加新的 export 方法

## 注意事项

1. **环境变量**: 必须设置 `OPENAI_API_KEY`，可选 `OPENAI_BASE_URL` 用于代理
2. **Python 版本**: 需 Python 3.11+
3. **单一职责**: BaseAgent 不应创建子类，通过 config 区分角色
4. **不可变消息**: Message 对象采用 frozen dataclass，历史记录不可修改
5. **状态机推进**: 由 Orchestrator 控制，Agent 只负责单次调用
