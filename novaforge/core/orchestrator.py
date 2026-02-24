"""Orchestrator 编排器模块。

基于有限状态机驱动多智能体辩论工作流：
INIT → DRAFTING → CRITIQUE ⇄ REVISE (×N轮) → SYNTHESIS → DONE
"""

from __future__ import annotations

from enum import Enum, auto
from typing import TYPE_CHECKING

from novaforge.core.agent import BaseAgent
from novaforge.core.blackboard import Role

if TYPE_CHECKING:
    from openai import OpenAI

    from novaforge.core.blackboard import Blackboard
    from novaforge.roles.prompts import AgentConfig
    from novaforge.utils.cli_ui import CliUI


class WorkflowState(Enum):
    """工作流状态枚举。"""

    INIT = auto()
    DRAFTING = auto()
    CRITIQUE = auto()
    REVISE = auto()
    SYNTHESIS = auto()
    DONE = auto()


class Orchestrator:
    """编排器，驱动多智能体辩论的状态机主循环。

    Attributes:
        blackboard: 共享黑板。
        ui: CLI 界面控制器。
        agents: 角色 → BaseAgent 实例的映射。
        state: 当前工作流状态。
    """

    def __init__(
        self,
        client: OpenAI,
        agent_configs: dict[Role, AgentConfig],
        blackboard: Blackboard,
        ui: CliUI,
    ) -> None:
        self.blackboard = blackboard
        self.ui = ui
        self.state = WorkflowState.INIT

        # 根据配置创建三个 Agent 实例
        self.agents: dict[Role, BaseAgent] = {}
        for role, config in agent_configs.items():
            self.agents[role] = BaseAgent(client=client, config=config)

    def run_workflow(self) -> str:
        """运行状态机主循环，返回最终文档内容。"""
        while self.state is not WorkflowState.DONE:
            match self.state:
                case WorkflowState.INIT:
                    self._handle_init()
                case WorkflowState.DRAFTING:
                    self._handle_drafting()
                case WorkflowState.CRITIQUE:
                    self._handle_critique()
                case WorkflowState.REVISE:
                    self._handle_revise()
                case WorkflowState.SYNTHESIS:
                    self._handle_synthesis()

        return self.blackboard.current_draft

    def _handle_init(self) -> None:
        """收集用户输入，初始化黑板。"""
        topic, doc_type, max_rounds = self.ui.get_user_input()
        self.blackboard.topic = topic
        self.blackboard.doc_type = doc_type
        self.blackboard.max_rounds = max_rounds

        self.ui.show_config_summary(self.blackboard)

        self.blackboard.add_message(
            Role.SYSTEM,
            f"辩论开始。主题：{topic}，文档类型：{doc_type}，最大轮次：{max_rounds}",
            tag="system",
        )
        self.state = WorkflowState.DRAFTING

    def _handle_drafting(self) -> None:
        """Proposer 提案 → Writer 初稿。"""
        self.ui.show_transition("提案与初稿")

        # Proposer 提案
        proposal = self._run_agent_with_display(
            role=Role.PROPOSER,
            extra_instruction=(
                f"请为以下主题撰写一份{self.blackboard.doc_type}的详细提案：\n"
                f"主题：{self.blackboard.topic}\n\n"
                "请提供完整的框架和核心内容。"
            ),
            tag="proposal",
        )

        # Writer 基于提案撰写初稿
        self.blackboard.update_draft(proposal)
        initial_draft = self._run_agent_with_display(
            role=Role.WRITER,
            extra_instruction=(
                "请基于提案者的方案，撰写完整的初稿文档。\n"
                "要求：结构完整、内容详实、格式规范（Markdown）。"
            ),
            tag="draft",
        )

        self.blackboard.update_draft(initial_draft)
        self.blackboard.increment_round()
        self.state = WorkflowState.CRITIQUE

    def _handle_critique(self) -> None:
        """Critic 审查，判断是否继续修订。"""
        self.ui.show_transition(f"第 {self.blackboard.round_count} 轮审查")

        self._run_agent_with_display(
            role=Role.CRITIC,
            extra_instruction=(
                "请对当前草稿进行全面审查。\n"
                "按优先级列出问题，并给出具体改进建议。"
            ),
            tag="critique",
        )

        if self.blackboard.has_reached_max_rounds:
            self.state = WorkflowState.SYNTHESIS
        else:
            self.state = WorkflowState.REVISE

    def _handle_revise(self) -> None:
        """Writer 根据最新 critique 修改草稿。"""
        self.ui.show_transition(f"第 {self.blackboard.round_count} 轮修订")

        # 获取最新的审查意见
        critiques = self.blackboard.get_messages_by_tag("critique")
        latest_critique = critiques[-1].content if critiques else ""

        revised = self._run_agent_with_display(
            role=Role.WRITER,
            extra_instruction=(
                "请根据审查者的反馈修改当前草稿。\n\n"
                f"审查意见：\n{latest_critique[:2000]}\n\n"
                "要求：精准针对问题改进，保留原有优点，输出完整修订后的文档。"
            ),
            tag="revision",
        )

        self.blackboard.update_draft(revised)
        self.blackboard.increment_round()
        self.state = WorkflowState.CRITIQUE

    def _handle_synthesis(self) -> None:
        """Writer 输出最终文档。"""
        self.ui.show_transition("最终整合")

        final = self._run_agent_with_display(
            role=Role.WRITER,
            extra_instruction=(
                "请综合所有轮次的讨论和修改，输出最终版本的文档。\n"
                "要求：\n"
                "1. 整合全部合理建议\n"
                "2. 确保内容完整、逻辑连贯\n"
                "3. 使用标准 Markdown 格式\n"
                "4. 可直接作为正式文档使用"
            ),
            tag="final",
        )

        self.blackboard.update_draft(final)
        self.ui.show_final_document(final)
        self.state = WorkflowState.DONE

    def _run_agent_with_display(
        self,
        role: Role,
        extra_instruction: str = "",
        tag: str = "",
    ) -> str:
        """调用 Agent 并通过 UI 流式显示，将结果写入 blackboard。

        Args:
            role: 目标角色。
            extra_instruction: 额外指令。
            tag: 消息标签。

        Returns:
            Agent 的完整输出文本。
        """
        agent = self.agents[role]
        config = agent.config

        self.ui.show_agent_thinking(config.name, config.color)

        try:
            stream = agent.run_stream(self.blackboard, extra_instruction)
            output = self.ui.stream_agent_output(stream, config.name, config.color)
        except Exception as e:
            error_msg = f"{config.name} 调用失败：{e}"
            self.ui.show_error(error_msg)
            raise

        self.blackboard.add_message(role, output, tag=tag)
        return output
