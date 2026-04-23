"""AgentSlot 枚举模块。

定义 Agent 实例的唯一标识枚举，与 Role（语义角色分类）解耦。
独立成模块以避免 orchestrator.py 和 prompts.py 之间的循环导入。
"""

from __future__ import annotations

from enum import Enum

from novaforge.core.blackboard import Role


class AgentSlot(Enum):
    """Agent 实例唯一标识枚举。

    同一 Role 可对应多个 AgentSlot（如两个 Proposer、两个 Critic）。
    """

    PROPOSER_A = "proposer_a"
    PROPOSER_B = "proposer_b"
    CRITIC_A = "critic_a"
    CRITIC_B = "critic_b"
    WRITER = "writer"


SLOT_TO_ROLE: dict[AgentSlot, Role] = {
    AgentSlot.PROPOSER_A: Role.PROPOSER,
    AgentSlot.PROPOSER_B: Role.PROPOSER,
    AgentSlot.CRITIC_A: Role.CRITIC,
    AgentSlot.CRITIC_B: Role.CRITIC,
    AgentSlot.WRITER: Role.WRITER,
}
