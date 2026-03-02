"""Orchestrator 编排器模块。

基于有限状态机驱动多智能体辩论工作流：
DRAFTING → CRITIQUE ⇄ REVISE (×N轮) → SYNTHESIS → DONE

用户交互（INIT）已移至 run.py 入口，编排器从 DRAFTING 状态开始。
阶段指令由 WorkflowDefinition 提供，编排器本身不包含硬编码提示词。
"""

from __future__ import annotations

from enum import Enum, auto
from typing import TYPE_CHECKING

from novaforge.core.agent import BaseAgent
from novaforge.core.blackboard import Role

if TYPE_CHECKING:
    from openai import OpenAI

    from novaforge.core.blackboard import Blackboard
    from novaforge.core.workflow import WorkflowDefinition
    from novaforge.roles.prompts import AgentConfig
    from novaforge.utils.cli_ui import CliUI


class WorkflowState(Enum):
    """工作流状态枚举。"""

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
        workflow: 工作流定义（提供各阶段指令模板）。
        agents: 角色 → BaseAgent 实例的映射。
        state: 当前工作流状态。
    """

    def __init__(
        self,
        client: OpenAI,
        agent_configs: dict[Role, AgentConfig],
        blackboard: Blackboard,
        ui: CliUI,
        workflow: WorkflowDefinition,
    ) -> None:
        self.blackboard = blackboard
        self.ui = ui
        self.workflow = workflow
        self.state = WorkflowState.DRAFTING

        # 根据配置创建三个 Agent 实例
        self.agents: dict[Role, BaseAgent] = {}
        for role, config in agent_configs.items():
            self.agents[role] = BaseAgent(client=client, config=config)

    def run_workflow(self) -> str:
        """运行状态机主循环，返回最终文档内容。"""
        while self.state is not WorkflowState.DONE:
            match self.state:
                case WorkflowState.DRAFTING:
                    self._handle_drafting()
                case WorkflowState.CRITIQUE:
                    self._handle_critique()
                case WorkflowState.REVISE:
                    self._handle_revise()
                case WorkflowState.SYNTHESIS:
                    self._handle_synthesis()

        return self.blackboard.current_draft

    def _handle_drafting(self) -> None:
        """Proposer 提案 → Writer 初稿。"""
        self.ui.show_transition("提案与初稿")

        stages = self.workflow.stages
        render = self.workflow.render_instruction
        topic = self.blackboard.topic
        doc_type = self.blackboard.doc_type

        # Proposer 提案
        proposal = self._run_agent_with_display(
            role=Role.PROPOSER,
            extra_instruction=render(
                stages.drafting.proposer_instruction,
                topic=topic,
                doc_type=doc_type,
            ),
            tag="proposal",
        )

        # Writer 基于提案撰写初稿
        self.blackboard.update_draft(proposal)
        initial_draft = self._run_agent_with_display(
            role=Role.WRITER,
            extra_instruction=render(
                stages.drafting.writer_instruction,
                doc_type=doc_type,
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
            extra_instruction=self.workflow.render_instruction(
                self.workflow.stages.critique.instruction,
                doc_type=self.blackboard.doc_type,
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
        latest_critique = critiques[-1].content[:2000] if critiques else ""

        revised = self._run_agent_with_display(
            role=Role.WRITER,
            extra_instruction=self.workflow.render_instruction(
                self.workflow.stages.revise.instruction,
                doc_type=self.blackboard.doc_type,
                latest_critique=latest_critique,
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
            extra_instruction=self.workflow.render_instruction(
                self.workflow.stages.synthesis.instruction,
                doc_type=self.blackboard.doc_type,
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
