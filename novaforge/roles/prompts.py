"""角色提示词与配置模块。

基于 WorkflowDefinition 动态生成 Proposer / Critic / Writer 三个角色的配置参数。
角色的系统提示词和温度参数由 JSON 工作流文件定义，本模块仅负责组装。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from novaforge.core.blackboard import Role

if TYPE_CHECKING:
    from novaforge.core.workflow import WorkflowDefinition

# ---------- UI 层配置（与文档类型无关） ----------

_ROLE_COLORS: dict[Role, str] = {
    Role.PROPOSER: "green",
    Role.CRITIC: "red",
    Role.WRITER: "blue",
}

_ROLE_NAMES: dict[Role, str] = {
    Role.PROPOSER: "提案者",
    Role.CRITIC: "审查者",
    Role.WRITER: "撰稿人",
}

# Role 枚举 → JSON 工作流中 roles 对象的键名
_ROLE_TO_CONFIG_KEY: dict[Role, str] = {
    Role.PROPOSER: "proposer",
    Role.CRITIC: "critic",
    Role.WRITER: "writer",
}


@dataclass(frozen=True, slots=True)
class AgentConfig:
    """智能体配置。

    Attributes:
        role: 角色枚举。
        name: 显示名称（中文）。
        color: rich 颜色标识。
        system_prompt: 系统提示词。
        model: 使用的模型名称。
        temperature: 生成温度。
        max_tokens: 最大输出 token 数。
    """

    role: Role
    name: str
    color: str
    system_prompt: str
    model: str = "gemini-3-flash-preview"
    temperature: float = 0.7
    max_tokens: int = 4096


def create_agent_configs(
    workflow: WorkflowDefinition,
    model: str = "gemini-3-flash-preview",
) -> dict[Role, AgentConfig]:
    """基于工作流定义创建所有角色的配置字典。

    从 workflow.roles 获取系统提示词和温度参数，
    从本模块的 _ROLE_NAMES/_ROLE_COLORS 获取 UI 展示信息。

    Args:
        workflow: 工作流定义实例。
        model: 所有角色共用的模型名称。
    """
    configs: dict[Role, AgentConfig] = {}
    role_configs = {
        Role.PROPOSER: workflow.roles.proposer,
        Role.CRITIC: workflow.roles.critic,
        Role.WRITER: workflow.roles.writer,
    }
    for role, role_config in role_configs.items():
        configs[role] = AgentConfig(
            role=role,
            name=_ROLE_NAMES[role],
            color=_ROLE_COLORS[role],
            system_prompt=role_config.system_prompt,
            model=model,
            temperature=role_config.temperature,
            max_tokens=role_config.max_tokens,
        )
    return configs
