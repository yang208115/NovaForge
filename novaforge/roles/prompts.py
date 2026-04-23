"""角色提示词与配置模块。

基于 WorkflowDefinition 动态生成五个 AgentSlot 的配置参数。
角色的系统提示词和温度参数由 JSON 工作流文件定义，本模块仅负责组装。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from novaforge.core.blackboard import Role
from novaforge.core.slots import SLOT_TO_ROLE, AgentSlot

if TYPE_CHECKING:
    from novaforge.core.workflow import WorkflowDefinition

# ---------- UI 层配置（以 AgentSlot 为键） ----------

_SLOT_COLORS: dict[AgentSlot, str] = {
    AgentSlot.PROPOSER_A: "green",
    AgentSlot.PROPOSER_B: "bright_green",
    AgentSlot.CRITIC_A: "red",
    AgentSlot.CRITIC_B: "bright_red",
    AgentSlot.WRITER: "blue",
}

_SLOT_NAMES: dict[AgentSlot, str] = {
    AgentSlot.PROPOSER_A: "提案者 A",
    AgentSlot.PROPOSER_B: "提案者 B",
    AgentSlot.CRITIC_A: "审查者 A",
    AgentSlot.CRITIC_B: "审查者 B",
    AgentSlot.WRITER: "撰稿人",
}


@dataclass(frozen=True, slots=True)
class AgentConfig:
    """智能体配置。

    Attributes:
        slot: AgentSlot 实例标识。
        role: 语义角色枚举。
        name: 显示名称（中文）。
        color: rich 颜色标识。
        system_prompt: 系统提示词。
        model: 使用的模型名称。
        temperature: 生成温度。
        max_tokens: 最大输出 token 数。
    """

    slot: AgentSlot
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
) -> dict[AgentSlot, AgentConfig]:
    """基于工作流定义创建所有 AgentSlot 的配置字典。

    从 workflow.roles 获取系统提示词和温度参数，
    从本模块的 _SLOT_NAMES/_SLOT_COLORS 获取 UI 展示信息。

    Args:
        workflow: 工作流定义实例。
        model: 所有角色共用的模型名称。
    """
    slot_to_role_config = {
        AgentSlot.PROPOSER_A: workflow.roles.proposer_a,
        AgentSlot.PROPOSER_B: workflow.roles.proposer_b,
        AgentSlot.CRITIC_A: workflow.roles.critic_a,
        AgentSlot.CRITIC_B: workflow.roles.critic_b,
        AgentSlot.WRITER: workflow.roles.writer,
    }

    configs: dict[AgentSlot, AgentConfig] = {}
    for slot, role_config in slot_to_role_config.items():
        configs[slot] = AgentConfig(
            slot=slot,
            role=SLOT_TO_ROLE[slot],
            name=_SLOT_NAMES[slot],
            color=_SLOT_COLORS[slot],
            system_prompt=role_config.system_prompt,
            model=model,
            temperature=role_config.temperature,
            max_tokens=role_config.max_tokens,
        )
    return configs
