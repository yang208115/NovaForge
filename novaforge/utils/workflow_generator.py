"""工作流生成器 CLI 工具。

通过交互式问答引导用户生成合法的工作流 JSON 文件，
避免手写 JSON 时的格式错误和约束违反。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import TYPE_CHECKING

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.rule import Rule
from rich.syntax import Syntax
from rich.text import Text

from novaforge.core.workflow import (
    _ALLOWED_TEMPLATE_VARS,
    _BUILTIN_WORKFLOWS_DIR,
    _TEMPLATE_VAR_RE,
    WorkflowDefinition,
    WorkflowRegistry,
    WorkflowValidationError,
    parse_workflow,
)
from novaforge.utils.cli_ui import COLOR_BANNER, COLOR_ERROR, COLOR_SUCCESS, COLOR_SYSTEM

if TYPE_CHECKING:
    from openai import OpenAI

# ID 格式正则：仅允许小写字母、数字和连字符
_ID_PATTERN = re.compile(r"^[a-z0-9-]+$")


# 工作流生成模式枚举
class _GeneratorMode(Enum):
    """工作流生成模式。"""

    SCRATCH = auto()  # 模式 1：从头创建
    TEMPLATE = auto()  # 模式 2：基于模板
    AI = auto()  # 模式 3：AI 生成


@dataclass
class _Step1Result:
    """步骤 1 返回值，包含模式和相关数据。"""

    mode: _GeneratorMode
    data: dict | None = None  # TEMPLATE 模式：模板 dict
    user_description: str = ""  # AI 模式：自然语言描述


# AI 生成 System Prompt（长常量）
_AI_GENERATION_SYSTEM_PROMPT = """你是一个工作流生成专家，根据用户的自然语言描述生成标准的工作流配置 JSON。

请按照以下 JSON Schema 生成完整的工作流配置：

{
    "schema_version": "2.0",
    "metadata": {
        "id": "工作流唯一标识（仅小写字母、数字和连字符）",
        "name": "工作流名称",
        "description": "工作流描述",
        "version": "2.0.0"
    },
    "roles": {
        "proposer_a": {
            "system_prompt": "提案者 A 角色提示词（偏创新/宏观）",
            "temperature": 0.8,
            "max_tokens": 4096
        },
        "proposer_b": {
            "system_prompt": "提案者 B 角色提示词（偏务实/细节）",
            "temperature": 0.7,
            "max_tokens": 4096
        },
        "critic_a": {
            "system_prompt": "审查者 A 角色提示词（偏战略/宏观视角）",
            "temperature": 0.5,
            "max_tokens": 4096
        },
        "critic_b": {
            "system_prompt": "审查者 B 角色提示词（偏执行/细节视角）",
            "temperature": 0.5,
            "max_tokens": 4096
        },
        "writer": {
            "system_prompt": "撰稿者角色提示词",
            "temperature": 0.6,
            "max_tokens": 4096
        }
    },
    "stages": {
        "proposal": {
            "proposer_a_instruction": "提案者 A 在 PROPOSAL 阶段的指令",
            "proposer_b_instruction": "提案者 B 在 PROPOSAL 阶段的指令"
        },
        "review": {
            "instruction": "交叉审查阶段指令"
        },
        "draft": {
            "instruction": "综合撰稿阶段指令"
        },
        "debate": {
            "instruction": "交叉辩论阶段指令"
        },
        "rewrite": {
            "instruction": "修稿阶段指令"
        }
    }
}

【关键要求】
1. metadata.id 必须仅包含小写字母（a-z）、数字（0-9）和连字符（-），不能为空
2. metadata 的 name、description、version 都必须是非空字符串
3. 每个 role 都必须有 system_prompt、temperature、max_tokens
4. temperature 的范围是 0.0-2.0
5. max_tokens 通常为 4096，可根据场景调整
6. 所有 stage 指令都必须是非空字符串
7. 指令中可使用的模板变量只有：{topic}、{doc_type}、{proposal_a}、{proposal_b}、{latest_reviews}、{latest_debate}
8. 必须直接输出完整的 JSON 对象，不要加入代码块标记或额外说明
9. proposer_a 和 proposer_b 应从不同视角提案
10. critic_a 和 critic_b 应从不同维度审查

【生成原则】
- 根据用户描述推断工作流的具体用途，生成符合该用途的角色 system_prompt
- 生成的指令应具体、可操作、符合多角色协作的逻辑
- 使用中文编写所有提示词和指令"""


def _build_ai_user_prompt(description: str) -> str:
    """构造首次 AI 生成的 user message。"""
    return f"""请根据以下用户需求生成完整的工作流配置 JSON：

{description}"""


def _build_ai_retry_prompt(description: str, prev_output: str, error: str) -> str:
    """构造包含错误反馈的重试 user message。"""
    return f"""根据用户需求生成工作流配置 JSON（第二次尝试）：

【原始需求】
{description}

【上一次生成结果】
{prev_output}

【修正要求】
上一次生成出现了以下问题：
{error}

请根据修正要求生成新的工作流配置 JSON，直接输出完整 JSON，不要加代码块标记。"""


def validate_template_vars(text: str) -> list[str]:
    """检查文本中的模板变量是否在白名单内。

    Args:
        text: 含 {var} 占位符的指令模板字符串。

    Returns:
        非法变量名称列表（已排序），空列表表示全部合法。
    """
    found_vars = set(_TEMPLATE_VAR_RE.findall(text))
    invalid = found_vars - _ALLOWED_TEMPLATE_VARS
    return sorted(invalid)


def is_valid_workflow_id(workflow_id: str) -> bool:
    """检查工作流 ID 是否合法（仅限小写字母、数字和连字符）。"""
    return bool(_ID_PATTERN.match(workflow_id))


@dataclass
class WorkflowDraft:
    """可变工作流数据容器，收集用户输入后转换为 parse_workflow 兼容的 dict。"""

    # 元数据
    id: str = ""
    name: str = ""
    description: str = ""
    version: str = "2.0.0"
    # 角色配置（每个是 dict，含 system_prompt / temperature / max_tokens）
    proposer_a: dict = field(default_factory=dict)
    proposer_b: dict = field(default_factory=dict)
    critic_a: dict = field(default_factory=dict)
    critic_b: dict = field(default_factory=dict)
    writer: dict = field(default_factory=dict)
    # 阶段指令
    proposal_a_instruction: str = ""
    proposal_b_instruction: str = ""
    review_instruction: str = ""
    draft_instruction: str = ""
    debate_instruction: str = ""
    rewrite_instruction: str = ""

    def to_dict(self) -> dict:
        """转换为与 parse_workflow() 兼容的完整 dict。"""
        return {
            "schema_version": "2.0",
            "metadata": {
                "id": self.id,
                "name": self.name,
                "description": self.description,
                "version": self.version,
            },
            "roles": {
                "proposer_a": dict(self.proposer_a),
                "proposer_b": dict(self.proposer_b),
                "critic_a": dict(self.critic_a),
                "critic_b": dict(self.critic_b),
                "writer": dict(self.writer),
            },
            "stages": {
                "proposal": {
                    "proposer_a_instruction": self.proposal_a_instruction,
                    "proposer_b_instruction": self.proposal_b_instruction,
                },
                "review": {
                    "instruction": self.review_instruction,
                },
                "draft": {
                    "instruction": self.draft_instruction,
                },
                "debate": {
                    "instruction": self.debate_instruction,
                },
                "rewrite": {
                    "instruction": self.rewrite_instruction,
                },
            },
        }


class WorkflowGenerator:
    """交互式工作流生成器，通过 7 步引导用户创建合法的工作流 JSON 文件。

    通过依赖注入 Console、WorkflowRegistry 和 OpenAI client 实现可测试性。
    """

    def __init__(
        self,
        console: Console | None = None,
        registry: WorkflowRegistry | None = None,
        openai_client: OpenAI | None = None,
    ) -> None:
        self.console = console or Console()
        self.registry = registry or WorkflowRegistry.create_default()
        self._openai_client = openai_client

    # ---------- 公开入口 ----------

    def run(self) -> None:
        """启动交互式工作流生成流程。"""
        self._step0_banner()
        step1 = self._step1_choose_mode()
        template_data: dict | None = None
        prefill_id = False

        # 处理 AI 生成模式
        if step1.mode is _GeneratorMode.AI:
            ai_result = self._step1b_ai_generate(step1.user_description)
            if ai_result is not None:
                template_data = ai_result
                prefill_id = True
            else:
                # AI 全部失败 → 降级到手动模式
                self.console.print(
                    Panel(
                        "AI 生成失败，切换到手动填写模式。",
                        border_style=COLOR_ERROR,
                    )
                )
        elif step1.mode is _GeneratorMode.TEMPLATE:
            template_data = step1.data
            prefill_id = False

        while True:
            draft = WorkflowDraft()
            if template_data:
                self._prefill_draft(draft, template_data, prefill_id=prefill_id)

            self._step2_metadata(draft)
            self._step3_roles(draft)
            self._step4_stages(draft)

            if not self._step5_preview(draft):
                template_data = draft.to_dict()
                prefill_id = True
                continue

            path = self._step6_save_path(draft)

            if self._step7_validate_and_save(draft, path):
                break

            # 验证失败，回到编辑流程
            template_data = draft.to_dict()
            prefill_id = True

    # ---------- 步骤实现 ----------

    def _step0_banner(self) -> None:
        """步骤 0：显示欢迎横幅。"""
        panel = Panel(
            Text("NovaForge 工作流生成器", style="bold white", justify="center"),
            subtitle="交互式创建工作流 JSON 文件",
            border_style=COLOR_BANNER,
            expand=False,
        )
        self.console.print(panel)
        self.console.print()

    def _step1_choose_mode(self) -> _Step1Result:
        """步骤 1：选择创建模式。

        Returns:
            _Step1Result 对象，包含模式和相关数据。
        """
        self.console.print(f"[bold {COLOR_SYSTEM}]选择创建模式：[/]")
        self.console.print("  1. 从头创建")
        self.console.print("  2. 基于现有工作流创建")
        if self._openai_client is not None:
            self.console.print("  3. AI 自动生成")
        self.console.print()

        choices = ["1", "2"]
        if self._openai_client is not None:
            choices.append("3")

        choice = IntPrompt.ask(
            "请选择",
            choices=choices,
            default=1,
            console=self.console,
        )

        if choice == 1:
            return _Step1Result(mode=_GeneratorMode.SCRATCH)

        if choice == 2:
            # 模式 2：列出现有工作流
            names = self.registry.available_names
            if not names:
                self.console.print(f"[{COLOR_ERROR}]未找到现有工作流，将从头创建。[/]")
                return _Step1Result(mode=_GeneratorMode.SCRATCH)

            self.console.print()
            self.console.print(f"[bold {COLOR_SYSTEM}]可用工作流：[/]")
            for i, name in enumerate(names, 1):
                self.console.print(f"  {i}. {name}")
            self.console.print()

            idx = IntPrompt.ask(
                "选择模板工作流",
                choices=[str(i) for i in range(1, len(names) + 1)],
                default=1,
                console=self.console,
            )
            selected_name = names[idx - 1]

            wf = self.registry.get_by_name(selected_name)
            template_data = self._workflow_to_dict(wf)
            return _Step1Result(mode=_GeneratorMode.TEMPLATE, data=template_data)

        # choice == 3：模式 3（AI 生成）
        description = self._prompt_nonempty("请描述您想要的工作流（自然语言）")
        return _Step1Result(mode=_GeneratorMode.AI, user_description=description)

    def _step1b_ai_generate(self, description: str) -> dict | None:
        """步骤 1b：调用 AI 生成工作流配置（最多 2 次重试）。

        Args:
            description: 用户输入的自然语言工作流描述。

        Returns:
            生成的工作流 dict，或 None 表示全部失败。
        """
        assert self._openai_client is not None, "OpenAI client 不可用"

        self.console.print()
        self.console.print(
            Panel(
                "正在调用 AI 生成工作流配置，请稍候...",
                border_style=COLOR_SYSTEM,
            )
        )

        max_retries = 2
        prev_output = ""

        for attempt in range(1, max_retries + 1):
            try:
                # 构造 user prompt
                if attempt == 1:
                    user_prompt = _build_ai_user_prompt(description)
                else:
                    error_msg = self._get_last_error_message(prev_output)
                    user_prompt = _build_ai_retry_prompt(description, prev_output, error_msg)

                # 调用 OpenAI API
                raw_output = self._call_openai_for_workflow(
                    _AI_GENERATION_SYSTEM_PROMPT, user_prompt
                )
                prev_output = raw_output

                # 验证输出
                validation_error = self._validate_ai_output(raw_output)
                if validation_error is None:
                    # 验证成功，解析并返回
                    data = json.loads(raw_output)
                    self.console.print(
                        Panel(
                            "AI 生成成功！",
                            border_style=COLOR_SUCCESS,
                        )
                    )
                    return dict(data) if isinstance(data, dict) else None

                # 验证失败，记录错误，进行下一次重试
                self.console.print(
                    Panel(
                        f"第 {attempt} 次尝试出现问题：{validation_error}\n"
                        f"正在自动修正...",
                        border_style=COLOR_ERROR,
                    )
                )

            except Exception as e:
                error_str = str(e)
                # 认证错误不重试
                if "authentication" in error_str.lower() or "api_key" in error_str.lower():
                    self.console.print(
                        Panel(
                            f"API 认证失败：{error_str}",
                            border_style=COLOR_ERROR,
                        )
                    )
                    return None

                # 其他错误进行重试
                self.console.print(
                    Panel(
                        f"第 {attempt} 次尝试出现错误：{error_str}\n"
                        f"正在重试...",
                        border_style=COLOR_ERROR,
                    )
                )

        # 全部失败
        self.console.print(
            Panel(
                f"AI 生成失败（已尝试 {max_retries} 次），"
                "您可以选择手动创建或基于现有工作流创建。",
                border_style=COLOR_ERROR,
            )
        )
        return None

    def _call_openai_for_workflow(self, system: str, user: str) -> str:
        """调用 OpenAI API 生成工作流 JSON。

        Args:
            system: 系统提示词。
            user: 用户提示词。

        Returns:
            API 响应的文本内容。

        Raises:
            Exception: API 调用失败时抛出。
        """
        assert self._openai_client is not None, "OpenAI client 不可用"

        response = self._openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.3,
            max_tokens=4096,
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content or ""

    def _validate_ai_output(self, raw_json: str) -> str | None:
        """验证 AI 输出是否为合法的工作流 JSON。

        Args:
            raw_json: AI 返回的原始字符串。

        Returns:
            None 表示验证成功，否则返回错误描述字符串。
        """
        # 尝试解析 JSON
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError as e:
            return f"JSON 解析失败：{str(e)}"

        # 尝试用 parse_workflow 验证
        try:
            parse_workflow(data)
        except WorkflowValidationError as e:
            return f"工作流验证失败：{str(e)}"

        return None

    @staticmethod
    def _get_last_error_message(prev_output: str) -> str:
        """从之前的输出中提取错误信息（用于重试 prompt）。

        简单实现：直接返回前 200 个字符。
        """
        if len(prev_output) > 200:
            return prev_output[:200] + "...（输出过长，已截断）"
        return prev_output

    def _step2_metadata(self, draft: WorkflowDraft) -> None:
        """步骤 2：填写元数据。"""
        self.console.print()
        self.console.print(Rule("步骤 2：填写元数据", style=COLOR_SYSTEM))

        # id：正则校验循环
        while True:
            if draft.id:
                id_input = Prompt.ask(
                    "工作流 ID（仅限小写字母、数字和连字符）",
                    default=draft.id,
                    console=self.console,
                ).strip()
            else:
                id_input = Prompt.ask(
                    "工作流 ID（仅限小写字母、数字和连字符）",
                    console=self.console,
                ).strip()
            if is_valid_workflow_id(id_input):
                draft.id = id_input
                break
            self.console.print(f"[{COLOR_ERROR}]ID 格式无效，仅允许 a-z, 0-9, -[/]")

        # name / description：非空校验
        draft.name = self._prompt_nonempty("工作流名称", draft.name)
        draft.description = self._prompt_nonempty("工作流描述", draft.description)

        # version：带默认值
        draft.version = Prompt.ask(
            "版本号",
            default=draft.version or "2.0.0",
            console=self.console,
        ).strip()

    def _step3_roles(self, draft: WorkflowDraft) -> None:
        """步骤 3：依次配置 5 个角色。"""
        self.console.print()
        self.console.print(Rule("步骤 3：配置角色", style=COLOR_SYSTEM))

        role_specs = [
            ("proposer_a", "提案者 A (Proposer A)"),
            ("proposer_b", "提案者 B (Proposer B)"),
            ("critic_a", "审查者 A (Critic A)"),
            ("critic_b", "审查者 B (Critic B)"),
            ("writer", "撰稿者 (Writer)"),
        ]
        for attr_name, label in role_specs:
            current = getattr(draft, attr_name)
            result = self._configure_role(label, current)
            setattr(draft, attr_name, result)

    def _step4_stages(self, draft: WorkflowDraft) -> None:
        """步骤 4：配置各阶段指令，输入后即时校验模板变量白名单。"""
        self.console.print()
        self.console.print(Rule("步骤 4：配置阶段指令", style=COLOR_SYSTEM))

        # 显示变量白名单
        vars_display = ", ".join(f"{{{v}}}" for v in sorted(_ALLOWED_TEMPLATE_VARS))
        self.console.print(f"[{COLOR_SYSTEM}]可用模板变量：{vars_display}[/]")
        self.console.print()

        stage_specs = [
            ("proposal_a_instruction", "PROPOSAL 阶段 - 提案者 A 指令"),
            ("proposal_b_instruction", "PROPOSAL 阶段 - 提案者 B 指令"),
            ("review_instruction", "REVIEW 阶段指令"),
            ("draft_instruction", "DRAFT 阶段指令"),
            ("debate_instruction", "DEBATE 阶段指令"),
            ("rewrite_instruction", "REWRITE 阶段指令"),
        ]

        for attr_name, label in stage_specs:
            current = getattr(draft, attr_name)
            while True:
                value = self._prompt_multiline(label, current)
                if not value:
                    self.console.print(f"[{COLOR_ERROR}]指令不能为空，请重新输入。[/]")
                    current = ""
                    continue
                invalid = validate_template_vars(value)
                if not invalid:
                    setattr(draft, attr_name, value)
                    break
                self.console.print(
                    f"[{COLOR_ERROR}]包含非法模板变量：{', '.join(invalid)}，"
                    f"允许的变量：{vars_display}。请重新输入。[/]"
                )
                # 保留用户输入作为下次默认值方便修改
                current = value

    def _step5_preview(self, draft: WorkflowDraft) -> bool:
        """步骤 5：JSON 语法高亮预览，确认后继续。

        Returns:
            True 确认，False 返回重新编辑。
        """
        self.console.print()
        self.console.print(Rule("步骤 5：预览生成结果", style=COLOR_SYSTEM))

        json_str = json.dumps(draft.to_dict(), indent=2, ensure_ascii=False)
        syntax = Syntax(json_str, "json", theme="monokai", line_numbers=True)
        self.console.print(syntax)
        self.console.print()

        return Confirm.ask("确认此配置？", console=self.console, default=True)

    def _step6_save_path(self, draft: WorkflowDraft) -> Path:
        """步骤 6：选择保存路径，文件已存在时确认覆盖。"""
        self.console.print()
        self.console.print(Rule("步骤 6：选择保存路径", style=COLOR_SYSTEM))

        default_path = _BUILTIN_WORKFLOWS_DIR / f"{draft.id}.json"

        while True:
            path_str = Prompt.ask(
                "保存路径",
                default=str(default_path),
                console=self.console,
            )
            path = Path(path_str)

            if not path.exists():
                return path

            if Confirm.ask(
                f"文件 {path} 已存在，是否覆盖？",
                console=self.console,
                default=False,
            ):
                return path

    def _step7_validate_and_save(self, draft: WorkflowDraft, path: Path) -> bool:
        """步骤 7：最终验证并保存 JSON 文件。

        Returns:
            True 保存成功，False 验证失败需重新编辑。
        """
        self.console.print()
        self.console.print(Rule("步骤 7：验证并保存", style=COLOR_SYSTEM))

        data = draft.to_dict()

        try:
            parse_workflow(data)
        except WorkflowValidationError as e:
            self.console.print(Panel(
                str(e),
                title="验证失败",
                border_style=COLOR_ERROR,
            ))
            return False

        # 确保目标目录存在
        path.parent.mkdir(parents=True, exist_ok=True)

        json_str = json.dumps(data, indent=2, ensure_ascii=False)
        path.write_text(json_str, encoding="utf-8")

        self.console.print(Panel(
            f"工作流已保存至：{path}",
            title="保存成功",
            border_style=COLOR_SUCCESS,
        ))
        return True

    # ---------- 辅助方法 ----------

    def _configure_role(self, role_label: str, current: dict) -> dict:
        """配置单个角色，收集 system_prompt / temperature / max_tokens。

        有现有值时先预览，允许用户选择保留不修改。
        """
        self.console.print(f"\n[bold {COLOR_SYSTEM}]配置 {role_label}：[/]")

        if current.get("system_prompt"):
            # 预览现有配置
            prompt_preview = current["system_prompt"]
            if len(prompt_preview) > 200:
                prompt_preview = prompt_preview[:200] + "..."
            preview_text = (
                f"[bold]system_prompt:[/]\n{prompt_preview}\n\n"
                f"[bold]temperature:[/] {current.get('temperature', 0.7)}\n"
                f"[bold]max_tokens:[/] {current.get('max_tokens', 4096)}"
            )
            self.console.print(Panel(
                preview_text,
                title=f"{role_label} 当前配置",
                border_style=COLOR_SYSTEM,
            ))
            if not Confirm.ask("是否修改？", console=self.console, default=False):
                return dict(current)

        # 收集 system_prompt（非空校验）
        while True:
            system_prompt = self._prompt_multiline(
                f"{role_label} 系统提示词",
                current.get("system_prompt", ""),
            )
            if system_prompt.strip():
                break
            self.console.print(f"[{COLOR_ERROR}]系统提示词不能为空[/]")

        # 收集 temperature（范围校验）
        temp_default = current.get("temperature", 0.7)
        while True:
            temp_str = Prompt.ask(
                "temperature (0.0-2.0)",
                default=str(temp_default),
                console=self.console,
            )
            try:
                temperature = float(temp_str)
                if 0.0 <= temperature <= 2.0:
                    break
            except ValueError:
                pass
            self.console.print(f"[{COLOR_ERROR}]请输入 0.0 到 2.0 之间的浮点数[/]")

        # 收集 max_tokens
        max_tokens = IntPrompt.ask(
            "max_tokens",
            default=current.get("max_tokens", 4096),
            console=self.console,
        )

        return {
            "system_prompt": system_prompt,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

    def _prompt_multiline(self, label: str, default: str = "") -> str:
        """多行输入辅助。

        有默认值时先 Panel 预览，Confirm.ask 决定是否修改。
        使用 input("> ") 逐行收集，空行结束。
        无输入时回退到默认值。
        """
        if default:
            self.console.print(Panel(default, title="当前值", border_style=COLOR_SYSTEM))
            if not Confirm.ask("是否修改？", console=self.console, default=False):
                return default

        self.console.print(f"[{COLOR_SYSTEM}]{label}（输入空行结束）：[/]")
        lines: list[str] = []
        while True:
            try:
                line = input("> ")
            except EOFError:
                break
            if not line:
                break
            lines.append(line)

        result = "\n".join(lines)
        return result if result else default

    def _prompt_nonempty(self, label: str, default: str = "") -> str:
        """循环提示直到获得非空输入。有默认值时显示为 Prompt 默认选项。"""
        while True:
            if default:
                value = Prompt.ask(label, default=default, console=self.console).strip()
            else:
                value = Prompt.ask(label, console=self.console).strip()
            if value:
                return value
            self.console.print(f"[{COLOR_ERROR}]输入不能为空，请重新输入。[/]")

    @staticmethod
    def _prefill_draft(
        draft: WorkflowDraft,
        data: dict,
        *,
        prefill_id: bool = False,
    ) -> None:
        """从模板 dict 预填充 WorkflowDraft 字段。

        Args:
            draft: 要填充的草稿对象。
            data: 模板工作流的原始 dict。
            prefill_id: 是否预填 id（模式 2 初始时为 False，重新编辑时为 True）。
        """
        meta = data.get("metadata", {})
        if prefill_id:
            draft.id = meta.get("id", "")
        draft.name = meta.get("name", "")
        draft.description = meta.get("description", "")
        draft.version = meta.get("version", "2.0.0")

        roles = data.get("roles", {})
        draft.proposer_a = dict(roles.get("proposer_a", {}))
        draft.proposer_b = dict(roles.get("proposer_b", {}))
        draft.critic_a = dict(roles.get("critic_a", {}))
        draft.critic_b = dict(roles.get("critic_b", {}))
        draft.writer = dict(roles.get("writer", {}))

        stages = data.get("stages", {})
        proposal = stages.get("proposal", {})
        draft.proposal_a_instruction = proposal.get("proposer_a_instruction", "")
        draft.proposal_b_instruction = proposal.get("proposer_b_instruction", "")
        draft.review_instruction = stages.get("review", {}).get("instruction", "")
        draft.draft_instruction = stages.get("draft", {}).get("instruction", "")
        draft.debate_instruction = stages.get("debate", {}).get("instruction", "")
        draft.rewrite_instruction = stages.get("rewrite", {}).get("instruction", "")

    @staticmethod
    def _workflow_to_dict(wf: WorkflowDefinition) -> dict:
        """将 WorkflowDefinition 转换回原始 dict 格式。"""
        return {
            "schema_version": wf.schema_version,
            "metadata": {
                "id": wf.metadata.id,
                "name": wf.metadata.name,
                "description": wf.metadata.description,
                "version": wf.metadata.version,
            },
            "roles": {
                "proposer_a": {
                    "system_prompt": wf.roles.proposer_a.system_prompt,
                    "temperature": wf.roles.proposer_a.temperature,
                    "max_tokens": wf.roles.proposer_a.max_tokens,
                },
                "proposer_b": {
                    "system_prompt": wf.roles.proposer_b.system_prompt,
                    "temperature": wf.roles.proposer_b.temperature,
                    "max_tokens": wf.roles.proposer_b.max_tokens,
                },
                "critic_a": {
                    "system_prompt": wf.roles.critic_a.system_prompt,
                    "temperature": wf.roles.critic_a.temperature,
                    "max_tokens": wf.roles.critic_a.max_tokens,
                },
                "critic_b": {
                    "system_prompt": wf.roles.critic_b.system_prompt,
                    "temperature": wf.roles.critic_b.temperature,
                    "max_tokens": wf.roles.critic_b.max_tokens,
                },
                "writer": {
                    "system_prompt": wf.roles.writer.system_prompt,
                    "temperature": wf.roles.writer.temperature,
                    "max_tokens": wf.roles.writer.max_tokens,
                },
            },
            "stages": {
                "proposal": {
                    "proposer_a_instruction": wf.stages.proposal.proposer_a_instruction,
                    "proposer_b_instruction": wf.stages.proposal.proposer_b_instruction,
                },
                "review": {"instruction": wf.stages.review.instruction},
                "draft": {"instruction": wf.stages.draft.instruction},
                "debate": {"instruction": wf.stages.debate.instruction},
                "rewrite": {"instruction": wf.stages.rewrite.instruction},
            },
        }


def main() -> None:
    """CLI 入口点。"""
    try:
        from dotenv import load_dotenv
    except ImportError:
        pass
    else:
        load_dotenv()

    openai_client: OpenAI | None = None
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI

            kwargs: dict[str, str] = {"api_key": api_key}
            base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
            if base_url:
                kwargs["base_url"] = base_url
            openai_client = OpenAI(**kwargs)  # type: ignore
        except ImportError:
            Console().print(
                "[yellow]提示：OpenAI 库未安装，AI 生成模式不可用。[/]"
            )
    else:
        Console().print(
            "[yellow]提示：未检测到 OPENAI_API_KEY 环境变量，AI 生成模式不可用。[/]"
        )

    WorkflowGenerator(openai_client=openai_client).run()


if __name__ == "__main__":
    main()
