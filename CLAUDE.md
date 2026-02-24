# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概览

NovaForge 是一个**多智能体协作与建设性辩论** CLI 应用，通过 OpenAI API 驱动多角色智能体进行结构化辩论，生成高质量商业计划书。

**核心特性**：
- 多角色智能体系统（Proposer, Critic, Writer）
- 有限状态机驱动的辩论工作流
- 共享黑板模式存储全局状态与消息历史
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

### 工作流状态机（FSM）

```
INIT (初始化)
  ↓
DRAFTING (提议人生成初稿)
  ↓
CRITIQUE (批评者分析和提建议)
  ↓
REVISE ↔ CRITIQUE (修订-批评循环，默认2轮)
  ↓
SYNTHESIS (综合者生成最终文档)
  ↓
DONE (完成)
```

**状态定义位置**: `novaforge/core/orchestrator.py::WorkflowState`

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
Message: 不可变消息记录（角色、内容、时间戳、轮次、标签）
Blackboard: 包含 history、current_draft、round_count、max_rounds
Role: 枚举（SYSTEM, PROPOSER, CRITIC, WRITER）
```

**常用方法**:
- `add_message()` - 记录消息到历史
- `update_draft()` - 更新当前草稿
- `increment_round()` - 递增轮次
- `get_history_for_llm()` - 格式化历史为 LLM API 格式
- `get_messages_by_tag()` / `get_messages_by_role()` - 筛选消息
- `context_summary` - 生成上下文摘要字符串

#### 2. Orchestrator (FSM 主循环)
**文件**: `novaforge/core/orchestrator.py`

**职责**:
- 驱动状态机主循环
- 按阶段协调不同 Agent 的执行
- 管理黑板和 UI 更新

**调用链**:
1. Orchestrator.run_workflow() 启动状态机
2. 每个状态调用对应 Agent 的 call() 方法
3. Agent 返回输出，Orchestrator 更新黑板
4. 状态机推进到下一阶段

#### 3. BaseAgent (通用智能体)
**文件**: `novaforge/core/agent.py`

**架构特点**: 单一基类 + 配置驱动，不创建子类
- 角色差异完全由 `AgentConfig.system_prompt` 决定
- 通过依赖注入 (DI) 获得 OpenAI client 和配置

**关键方法**:
- `build_messages()` - 构造 LLM 消息列表（系统提示 → 上下文 → 历史 → 指令）
- `call()` - 调用 OpenAI API 并返回流式/完整输出
- `call_streaming()` - 流式输出模式

**消息结构**:
1. System message: 角色系统提示
2. Context: 主题、文档类型、当前轮次摘要
3. Draft: 当前草稿预览
4. History: 近期消息历史（最多 10 条，每条最多 500 字）
5. Instruction: 本轮额外指令

#### 4. Agent Roles & Prompts
**文件**: `novaforge/roles/prompts.py`

**内容**:
- `AgentConfig` 数据类（system_prompt、model、temperature 等）
- `create_agent_configs()` 工厂函数，生成四个角色的配置：
  - **PROPOSER**: 初始提议人，生成初稿
  - **CRITIC**: 批评者，分析初稿并提建议
  - **WRITER**: 综合者，根据反馈生成最终文档
  - **SYSTEM**: 系统消息角色（辅助）

**扩展方式**: 修改 system_prompt 字符串即可调整角色行为，无需改代码

#### 5. Utilities
**文件**: `novaforge/utils/`
- `cli_ui.py`: Rich 相关的 CLI 展示（进度条、颜色输出等）
- `logger.py`: 日志导出（JSON 日志、Markdown 辩论过程、摘要生成）

## 开发指南

### 添加新的 Agent 角色

1. **修改 `novaforge/roles/prompts.py`**:
   ```python
   # 在 create_agent_configs() 中添加新角色配置
   Role.NEW_ROLE: AgentConfig(
       system_prompt="你的角色定义...",
       model="gpt-4",
       temperature=0.7,
   )
   ```

2. **修改 `novaforge/core/orchestrator.py`**:
   ```python
   # 在 WorkflowState 中添加新阶段（如需要）
   # 在 run_workflow() 的主循环中添加对新 Agent 的调用
   ```

3. **更新 `novaforge/core/blackboard.py`**:
   ```python
   # 若需要新角色，在 Role 枚举中添加
   ```

### 修改工作流

**编排器文件**: `novaforge/core/orchestrator.py::run_workflow()`

**当前流程**:
1. 初始化 → Proposer 草稿 → Critic 评价
2. 循环修订 (2 轮):
   - Proposer 修订 → Critic 评价
3. Writer 综合 → 完成

**修改方式**: 直接在 `run_workflow()` 中调整状态切换逻辑，例如修改 `max_rounds` 或添加新的条件分支。

### 测试策略

**当前状态**: 暂无测试代码（`tests/` 目录不存在）

**建议的测试结构**:
```
tests/
  ├── test_blackboard.py       # Blackboard 数据结构和方法
  ├── test_agent.py            # BaseAgent 消息构造和 API 调用
  ├── test_orchestrator.py     # 工作流状态机逻辑
  ├── test_prompts.py          # Agent 配置工厂函数
  └── conftest.py              # pytest fixtures (mock OpenAI client 等)
```

**编写测试时**:
- 使用 pytest fixtures 提供 mock OpenAI client
- 为 Blackboard 的 `add_message()`, `update_draft()` 等方法编写单元测试
- 模拟 Agent 的 API 调用，验证消息构造和状态更新逻辑
- 测试状态机的状态转移和条件判断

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
- 枚举: PascalCase，值为 lowercase (`Role.PROPOSER`, `WorkflowState.DRAFTING`)

**中文注释**: 所有文档字符串、函数说明使用中文

## 关键文件路径参考

| 功能 | 文件 |
|------|------|
| 入口点 | `run.py` |
| 共享状态管理 | `novaforge/core/blackboard.py` |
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
