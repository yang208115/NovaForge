"""Orchestrator 编排器模块。

基于有限状态机驱动双提案者+双审查者交叉辩论工作流：
PROPOSAL → REVIEW → DRAFT → [DEBATE → REWRITE] × max_rounds → DONE

用户交互（INIT）已移至 run.py 入口，编排器从 PROPOSAL 状态开始。
阶段指令由 WorkflowDefinition 提供，编排器本身不包含硬编码提示词。
"""

from __future__ import annotations

from enum import Enum, auto
from typing import TYPE_CHECKING

from novaforge.core.agent import BaseAgent
from novaforge.core.slots import SLOT_TO_ROLE, AgentSlot

if TYPE_CHECKING:
    from openai import OpenAI

    from novaforge.core.blackboard import Blackboard
    from novaforge.core.workflow import WorkflowDefinition
    from novaforge.roles.prompts import AgentConfig
    from novaforge.utils.cli_ui import CliUI


class WorkflowState(Enum):
    """工作流状态枚举。"""

    PROPOSAL = auto()
    REVIEW = auto()
    DRAFT = auto()
    DEBATE = auto()
    REWRITE = auto()
    DONE = auto()


class Orchestrator:
    """编排器，驱动双提案者+双审查者交叉辩论的状态机主循环。

    Attributes:
        blackboard: 共享黑板。
        ui: CLI 界面控制器。
        workflow: 工作流定义（提供各阶段指令模板）。
        agents: AgentSlot → BaseAgent 实例的映射。
        state: 当前工作流状态。
    """

    def __init__(
        self,
        client: OpenAI,
        agent_configs: dict[AgentSlot, AgentConfig],
        blackboard: Blackboard,
        ui: CliUI,
        workflow: WorkflowDefinition,
    ) -> None:
        self.blackboard = blackboard
        self.ui = ui
        self.workflow = workflow
        self.state = WorkflowState.PROPOSAL

        # 根据配置创建五个 Agent 实例
        self.agents: dict[AgentSlot, BaseAgent] = {}
        for slot, config in agent_configs.items():
            self.agents[slot] = BaseAgent(client=client, config=config)

    def run_workflow(self) -> str:
        """运行状态机主循环，返回最终文档内容。"""
        while self.state is not WorkflowState.DONE:
            match self.state:
                case WorkflowState.PROPOSAL:
                    self._handle_proposal()
                case WorkflowState.REVIEW:
                    self._handle_review()
                case WorkflowState.DRAFT:
                    self._handle_draft()
                case WorkflowState.DEBATE:
                    self._handle_debate()
                case WorkflowState.REWRITE:
                    self._handle_rewrite()

        return self.blackboard.current_draft

    def _handle_proposal(self) -> None:
        """双提案者各自生成独立提案。"""
        self.ui.show_transition("双提案")

        stages = self.workflow.stages
        render = self.workflow.render_instruction
        topic = self.blackboard.topic
        doc_type = self.blackboard.doc_type

        # Proposer A 提案
        proposal_a = self._run_agent_with_display(
            slot=AgentSlot.PROPOSER_A,
            extra_instruction=render(
                stages.proposal.proposer_a_instruction,
                topic=topic,
                doc_type=doc_type,
            ),
            tag="proposal",
        )

        # Proposer B 提案
        proposal_b = self._run_agent_with_display(
            slot=AgentSlot.PROPOSER_B,
            extra_instruction=render(
                stages.proposal.proposer_b_instruction,
                topic=topic,
                doc_type=doc_type,
            ),
            tag="proposal",
        )

        # 将两份提案暂存到草稿（合并），供后续阶段参考
        combined = f"## 提案 A\n\n{proposal_a}\n\n---\n\n## 提案 B\n\n{proposal_b}"
        self.blackboard.update_draft(combined)

        self.state = WorkflowState.REVIEW

    def _handle_review(self) -> None:
        """双审查者交叉审查，ABAB 循环 review_rounds 轮。"""
        review_rounds = self.blackboard.review_rounds
        self.ui.show_transition(f"交叉审查（{review_rounds} 轮）")

        proposal_a, proposal_b = self._get_proposal_texts()
        self._run_abab_loop(
            slots=[AgentSlot.CRITIC_A, AgentSlot.CRITIC_B],
            rounds=review_rounds,
            template=self.workflow.stages.review.instruction,
            tag="review",
            doc_type=self.blackboard.doc_type,
            proposal_a=proposal_a,
            proposal_b=proposal_b,
        )
        self.state = WorkflowState.DRAFT

    def _handle_draft(self) -> None:
        """Writer 综合提案和审查意见，撰写初稿。"""
        self.ui.show_transition("综合撰稿")

        proposal_a, proposal_b = self._get_proposal_texts()
        reviews = self.blackboard.get_messages_by_tag("review")
        latest_reviews = "\n\n---\n\n".join(
            f"[{r.sender}] {r.content[:1000]}" for r in reviews[-4:]
        )

        draft = self._run_agent_with_display(
            slot=AgentSlot.WRITER,
            extra_instruction=self.workflow.render_instruction(
                self.workflow.stages.draft.instruction,
                doc_type=self.blackboard.doc_type,
                proposal_a=proposal_a,
                proposal_b=proposal_b,
                latest_reviews=latest_reviews,
            ),
            tag="draft",
        )

        self.blackboard.update_draft(draft)
        self.blackboard.increment_round()
        self.state = WorkflowState.DEBATE

    def _handle_debate(self) -> None:
        """双审查者交叉辩论当前草稿，ABAB 循环 debate_rounds 轮。"""
        debate_rounds = self.blackboard.debate_rounds
        self.ui.show_transition(f"第 {self.blackboard.round_count} 轮交叉辩论（{debate_rounds} 轮）")

        self._run_abab_loop(
            slots=[AgentSlot.CRITIC_A, AgentSlot.CRITIC_B],
            rounds=debate_rounds,
            template=self.workflow.stages.debate.instruction,
            tag="debate",
            doc_type=self.blackboard.doc_type,
        )
        self.state = WorkflowState.REWRITE

    def _handle_rewrite(self) -> None:
        """Writer 根据辩论意见修改草稿，判断是否继续循环。"""
        self.ui.show_transition(f"第 {self.blackboard.round_count} 轮修稿")

        render = self.workflow.render_instruction
        doc_type = self.blackboard.doc_type

        # 收集最新辩论意见
        debates = self.blackboard.get_messages_by_tag("debate")
        latest_debate = "\n\n---\n\n".join(
            f"[{d.sender}] {d.content[:1000]}" for d in debates[-4:]
        )

        revised = self._run_agent_with_display(
            slot=AgentSlot.WRITER,
            extra_instruction=render(
                self.workflow.stages.rewrite.instruction,
                doc_type=doc_type,
                latest_debate=latest_debate,
            ),
            tag="rewrite",
        )

        self.blackboard.update_draft(revised)
        self.blackboard.increment_round()

        if self.blackboard.has_reached_max_rounds:
            self.ui.show_final_document(revised)
            self.state = WorkflowState.DONE
        else:
            self.state = WorkflowState.DEBATE

    def _get_proposal_texts(self, max_chars: int = 2000) -> tuple[str, str]:
        """从黑板历史中获取提案 A / B 的截断文本。

        Returns:
            (proposal_a_text, proposal_b_text) 元组。
        """
        proposals = self.blackboard.get_messages_by_tag("proposal")
        proposal_a = proposals[0].content[:max_chars] if proposals else ""
        proposal_b = proposals[1].content[:max_chars] if len(proposals) > 1 else ""
        return proposal_a, proposal_b

    def _run_abab_loop(
        self,
        slots: list[AgentSlot],
        rounds: int,
        template: str,
        tag: str,
        **render_kwargs: str,
    ) -> None:
        """执行 ABAB 交叉循环：每轮依次让 slots 中每个 Agent 执行一次。

        Args:
            slots: 参与循环的 AgentSlot 列表（按顺序轮流调用）。
            rounds: 循环总轮数。
            template: 指令模板字符串。
            tag: 写入黑板的消息标签。
            **render_kwargs: 传递给 render_instruction 的模板变量。
        """
        render = self.workflow.render_instruction
        instruction = render(template, **render_kwargs)
        for _ in range(rounds):
            for slot in slots:
                self._run_agent_with_display(slot=slot, extra_instruction=instruction, tag=tag)

    def _run_agent_with_display(
        self,
        slot: AgentSlot,
        extra_instruction: str = "",
        tag: str = "",
    ) -> str:
        """调用 Agent 并通过 UI 流式显示，将结果写入 blackboard。

        Args:
            slot: 目标 AgentSlot。
            extra_instruction: 额外指令。
            tag: 消息标签。

        Returns:
            Agent 的完整输出文本。
        """
        agent = self.agents[slot]
        config = agent.config

        self.ui.show_agent_thinking(config.name, config.color)

        try:
            stream = agent.run_stream(self.blackboard, extra_instruction)
            output = self.ui.stream_agent_output(stream, config.name, config.color)
        except Exception as e:
            error_msg = f"{config.name} 调用失败：{e}"
            self.ui.show_error(error_msg)
            raise

        role = SLOT_TO_ROLE[slot]
        self.blackboard.add_message(role, output, tag=tag, sender=slot.value)
        return output
