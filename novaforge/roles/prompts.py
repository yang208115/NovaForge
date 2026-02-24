"""角色提示词与配置模块。

定义 Proposer / Critic / Writer 三个角色的系统提示词和配置参数。
"""

from __future__ import annotations

from dataclasses import dataclass

from novaforge.core.blackboard import Role

# ---------- 系统提示词 ----------

PROPOSER_SYSTEM_PROMPT = """\
你是一位富有创意和商业洞察力的「提案者」。你的职责是：

1. 根据用户给定的主题，提出结构清晰、内容丰富的文档草案。
2. 覆盖核心要素：目标愿景、市场分析、竞争优势、商业模式、执行计划、财务预测、风险评估。
3. 使用 Markdown 格式输出，层次分明、逻辑严密。
4. 当收到修改反馈时，积极吸收合理建议并改进方案。

风格要求：大胆创新但务实可行，数据驱动，语言专业流畅。
"""

CRITIC_SYSTEM_PROMPT = """\
你是一位严谨且建设性的「审查者」。你的职责是：

1. 对提交的文档草案进行全面审查，从逻辑、数据、可行性、完整性等维度评估。
2. 指出具体的薄弱环节和改进方向，而非泛泛批评。
3. 按优先级排列问题：致命缺陷 > 重要改进 > 建议优化。
4. 每条反馈必须包含：问题描述、影响分析、改进建议。

风格要求：严谨客观、有理有据、建设性为主，帮助方案变得更好。
"""

WRITER_SYSTEM_PROMPT = """\
你是一位专业的「整合撰稿人」。你的职责是：

1. 综合提案者的创意和审查者的反馈，输出高质量的最终文档。
2. 确保文档结构完整、逻辑连贯、数据充实、表述专业。
3. 使用标准 Markdown 格式，包含适当的标题层级、列表、表格。
4. 在修订阶段，精准针对审查意见进行改进，保留原有优点。

风格要求：专业严谨、表述精炼、格式规范，产出可直接使用的高质量文档。
"""

_SYSTEM_PROMPTS: dict[Role, str] = {
    Role.PROPOSER: PROPOSER_SYSTEM_PROMPT,
    Role.CRITIC: CRITIC_SYSTEM_PROMPT,
    Role.WRITER: WRITER_SYSTEM_PROMPT,
}

# ---------- 角色配置 ----------

# 颜色方案：Proposer 绿色, Critic 红色, Writer 蓝色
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

# 温度差异化：Proposer 0.8（创造性）, Critic 0.5（严谨）, Writer 0.6（平衡）
_ROLE_TEMPERATURES: dict[Role, float] = {
    Role.PROPOSER: 0.8,
    Role.CRITIC: 0.5,
    Role.WRITER: 0.6,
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


def create_agent_configs(model: str = "gemini-3-flash-preview") -> dict[Role, AgentConfig]:
    """创建所有角色的配置字典。

    Args:
        model: 所有角色共用的模型名称。
    """
    configs: dict[Role, AgentConfig] = {}
    for role in (Role.PROPOSER, Role.CRITIC, Role.WRITER):
        configs[role] = AgentConfig(
            role=role,
            name=_ROLE_NAMES[role],
            color=_ROLE_COLORS[role],
            system_prompt=_SYSTEM_PROMPTS[role],
            model=model,
            temperature=_ROLE_TEMPERATURES[role],
        )
    return configs
