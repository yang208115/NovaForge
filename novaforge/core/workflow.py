"""工作流定义模块。

提供 JSON 工作流文件的数据模型、验证逻辑和注册中心，
实现文档类型配置与 Python 代码解耦。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

# 模板变量白名单：仅允许这些占位符出现在指令模板中
_ALLOWED_TEMPLATE_VARS = frozenset({"topic", "doc_type", "latest_critique"})

# 模板变量正则：匹配 {var_name} 形式的占位符
_TEMPLATE_VAR_RE = re.compile(r"\{(\w+)\}")

# 内置工作流目录：novaforge/workflows/
_BUILTIN_WORKFLOWS_DIR = Path(__file__).resolve().parent.parent / "workflows"


class WorkflowValidationError(ValueError):
    """工作流 JSON 验证失败时抛出。"""


# ---------- 数据模型（全部 frozen dataclass） ----------


@dataclass(frozen=True, slots=True)
class WorkflowMetadata:
    """工作流元数据。"""

    id: str
    name: str
    description: str
    version: str


@dataclass(frozen=True, slots=True)
class RoleConfig:
    """单个角色的配置。"""

    system_prompt: str
    temperature: float = 0.7
    max_tokens: int = 4096


@dataclass(frozen=True, slots=True)
class RolesConfig:
    """三个角色的配置集合。"""

    proposer: RoleConfig
    critic: RoleConfig
    writer: RoleConfig


@dataclass(frozen=True, slots=True)
class DraftingStage:
    """DRAFTING 阶段指令配置。"""

    proposer_instruction: str
    writer_instruction: str


@dataclass(frozen=True, slots=True)
class SingleInstructionStage:
    """通用单指令阶段配置（CRITIQUE / REVISE / SYNTHESIS 共用）。"""

    instruction: str


@dataclass(frozen=True, slots=True)
class StagesConfig:
    """全部阶段的指令配置。"""

    drafting: DraftingStage
    critique: SingleInstructionStage
    revise: SingleInstructionStage
    synthesis: SingleInstructionStage


@dataclass(frozen=True, slots=True)
class WorkflowDefinition:
    """顶层工作流定义，对应一个 JSON 文件。"""

    schema_version: str
    metadata: WorkflowMetadata
    roles: RolesConfig
    stages: StagesConfig

    def render_instruction(self, template: str, **kwargs: str) -> str:
        """渲染指令模板，将 {var} 占位符替换为实际值。

        Args:
            template: 含 {var} 占位符的指令模板字符串。
            **kwargs: 占位符名称 → 实际值的映射。

        Returns:
            渲染后的指令字符串。未提供值的占位符保持原样。
        """
        result = template
        for key, value in kwargs.items():
            result = result.replace(f"{{{key}}}", value)
        return result


# ---------- 验证逻辑 ----------


def _validate_raw(data: dict) -> None:
    """验证原始 JSON dict 的结构和内容。

    Args:
        data: 从 JSON 文件解析得到的字典。

    Raises:
        WorkflowValidationError: 验证失败时抛出。
    """
    # 顶层必填字段
    for key in ("schema_version", "metadata", "roles", "stages"):
        if key not in data:
            raise WorkflowValidationError(f"缺少顶层必填字段：{key}")

    # metadata 必填字段
    metadata = data["metadata"]
    if not isinstance(metadata, dict):
        raise WorkflowValidationError("metadata 必须是对象")
    for key in ("id", "name", "description", "version"):
        if key not in metadata:
            raise WorkflowValidationError(f"metadata 缺少必填字段：{key}")
        if not isinstance(metadata[key], str) or not metadata[key].strip():
            raise WorkflowValidationError(f"metadata.{key} 必须是非空字符串")

    # roles 必填字段
    roles = data["roles"]
    if not isinstance(roles, dict):
        raise WorkflowValidationError("roles 必须是对象")
    for role_key in ("proposer", "critic", "writer"):
        if role_key not in roles:
            raise WorkflowValidationError(f"roles 缺少必填角色：{role_key}")
        role_data = roles[role_key]
        if not isinstance(role_data, dict):
            raise WorkflowValidationError(f"roles.{role_key} 必须是对象")
        if "system_prompt" not in role_data:
            raise WorkflowValidationError(f"roles.{role_key} 缺少 system_prompt")
        if not isinstance(role_data["system_prompt"], str) or not role_data["system_prompt"].strip():
            raise WorkflowValidationError(f"roles.{role_key}.system_prompt 必须是非空字符串")

    # stages 必填字段
    stages = data["stages"]
    if not isinstance(stages, dict):
        raise WorkflowValidationError("stages 必须是对象")
    for stage_key in ("drafting", "critique", "revise", "synthesis"):
        if stage_key not in stages:
            raise WorkflowValidationError(f"stages 缺少必填阶段：{stage_key}")

    # drafting 阶段特殊检查
    drafting = stages["drafting"]
    if not isinstance(drafting, dict):
        raise WorkflowValidationError("stages.drafting 必须是对象")
    for field in ("proposer_instruction", "writer_instruction"):
        if field not in drafting:
            raise WorkflowValidationError(f"stages.drafting 缺少必填字段：{field}")

    # critique / revise / synthesis 检查 instruction 字段
    for stage_key in ("critique", "revise", "synthesis"):
        stage_data = stages[stage_key]
        if not isinstance(stage_data, dict):
            raise WorkflowValidationError(f"stages.{stage_key} 必须是对象")
        if "instruction" not in stage_data:
            raise WorkflowValidationError(f"stages.{stage_key} 缺少 instruction 字段")

    # 模板变量白名单校验：扫描所有指令模板中的 {var}
    all_templates = [
        ("stages.drafting.proposer_instruction", drafting["proposer_instruction"]),
        ("stages.drafting.writer_instruction", drafting["writer_instruction"]),
        ("stages.critique.instruction", stages["critique"]["instruction"]),
        ("stages.revise.instruction", stages["revise"]["instruction"]),
        ("stages.synthesis.instruction", stages["synthesis"]["instruction"]),
    ]
    for location, template in all_templates:
        if not isinstance(template, str):
            raise WorkflowValidationError(f"{location} 必须是字符串")
        found_vars = set(_TEMPLATE_VAR_RE.findall(template))
        invalid_vars = found_vars - _ALLOWED_TEMPLATE_VARS
        if invalid_vars:
            raise WorkflowValidationError(
                f"{location} 包含未知模板变量：{invalid_vars}，"
                f"允许的变量：{_ALLOWED_TEMPLATE_VARS}"
            )


# ---------- 解析 ----------


def parse_workflow(data: dict) -> WorkflowDefinition:
    """将原始 dict 解析为 WorkflowDefinition 对象。

    先执行验证，再构造数据模型。

    Args:
        data: 从 JSON 文件解析得到的字典。

    Returns:
        WorkflowDefinition 实例。

    Raises:
        WorkflowValidationError: 验证失败时抛出。
    """
    _validate_raw(data)

    metadata = WorkflowMetadata(
        id=data["metadata"]["id"],
        name=data["metadata"]["name"],
        description=data["metadata"]["description"],
        version=data["metadata"]["version"],
    )

    roles_data = data["roles"]
    roles = RolesConfig(
        proposer=RoleConfig(
            system_prompt=roles_data["proposer"]["system_prompt"],
            temperature=roles_data["proposer"].get("temperature", 0.7),
            max_tokens=roles_data["proposer"].get("max_tokens", 4096),
        ),
        critic=RoleConfig(
            system_prompt=roles_data["critic"]["system_prompt"],
            temperature=roles_data["critic"].get("temperature", 0.7),
            max_tokens=roles_data["critic"].get("max_tokens", 4096),
        ),
        writer=RoleConfig(
            system_prompt=roles_data["writer"]["system_prompt"],
            temperature=roles_data["writer"].get("temperature", 0.7),
            max_tokens=roles_data["writer"].get("max_tokens", 4096),
        ),
    )

    stages_data = data["stages"]
    stages = StagesConfig(
        drafting=DraftingStage(
            proposer_instruction=stages_data["drafting"]["proposer_instruction"],
            writer_instruction=stages_data["drafting"]["writer_instruction"],
        ),
        critique=SingleInstructionStage(
            instruction=stages_data["critique"]["instruction"],
        ),
        revise=SingleInstructionStage(
            instruction=stages_data["revise"]["instruction"],
        ),
        synthesis=SingleInstructionStage(
            instruction=stages_data["synthesis"]["instruction"],
        ),
    )

    return WorkflowDefinition(
        schema_version=data["schema_version"],
        metadata=metadata,
        roles=roles,
        stages=stages,
    )


# ---------- 注册中心 ----------


class WorkflowRegistry:
    """工作流注册中心，管理所有可用的工作流定义。

    扫描指定目录下的 JSON 文件并加载为 WorkflowDefinition。
    支持按 id 或 name 查询。
    """

    def __init__(self) -> None:
        self._by_id: dict[str, WorkflowDefinition] = {}
        self._by_name: dict[str, WorkflowDefinition] = {}

    def load_directory(self, directory: Path) -> None:
        """扫描目录下所有 .json 文件并加载。

        同 id 的工作流后加载的覆盖先加载的（用于用户自定义覆盖内置）。

        Args:
            directory: 包含工作流 JSON 文件的目录路径。

        Raises:
            WorkflowValidationError: 任一 JSON 文件验证失败时抛出。
        """
        if not directory.is_dir():
            return

        for json_file in sorted(directory.glob("*.json")):
            with open(json_file, encoding="utf-8") as f:
                data = json.load(f)
            workflow = parse_workflow(data)
            self._by_id[workflow.metadata.id] = workflow
            self._by_name[workflow.metadata.name] = workflow

    def get(self, workflow_id: str) -> WorkflowDefinition:
        """按 id 查询工作流定义。

        Raises:
            KeyError: 未找到指定 id 的工作流。
        """
        try:
            return self._by_id[workflow_id]
        except KeyError:
            available = ", ".join(self._by_id) or "（无）"
            raise KeyError(f"未找到工作流 id={workflow_id!r}，可用：{available}") from None

    def get_by_name(self, name: str) -> WorkflowDefinition:
        """按显示名称查询工作流定义。

        Raises:
            KeyError: 未找到指定名称的工作流。
        """
        try:
            return self._by_name[name]
        except KeyError:
            available = ", ".join(self._by_name) or "（无）"
            raise KeyError(f"未找到工作流 name={name!r}，可用：{available}") from None

    @property
    def available_names(self) -> list[str]:
        """返回所有可用工作流的显示名称列表。"""
        return list(self._by_name)

    @classmethod
    def create_default(cls, extra_dirs: list[Path] | None = None) -> WorkflowRegistry:
        """创建默认注册中心：先加载内置工作流，再加载用户自定义目录。

        用户自定义目录中同 id 的工作流会覆盖内置工作流。

        Args:
            extra_dirs: 额外的工作流目录列表（用户自定义）。
        """
        registry = cls()
        registry.load_directory(_BUILTIN_WORKFLOWS_DIR)
        for d in extra_dirs or []:
            registry.load_directory(d)
        return registry
