"""Blackboard 共享状态模块。

提供消息记录、草稿管理和轮次跟踪，作为多智能体协作的共享数据层。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class Role(Enum):
    """智能体角色枚举。"""

    SYSTEM = "system"
    PROPOSER = "proposer"
    CRITIC = "critic"
    WRITER = "writer"


@dataclass(frozen=True, slots=True)
class Message:
    """不可变消息记录。

    Attributes:
        role: 发送者角色。
        content: 消息内容。
        timestamp: 创建时间戳。
        round_number: 所属辩论轮次。
        tag: 消息标签，用于分类检索（如 "proposal" / "review" / "debate"）。
        sender: 具体发送者标识（如 "proposer_a" / "critic_b"），用于区分同角色多实例。
    """

    role: Role
    content: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    round_number: int = 0
    tag: str = ""
    sender: str = ""


@dataclass
class Blackboard:
    """多智能体共享黑板，承载整个辩论过程的状态。

    Attributes:
        topic: 用户输入的主题。
        doc_type: 目标文档类型。
        history: 全部消息历史。
        current_draft: 当前草稿内容。
        round_count: 已完成的辩论轮次。
        max_rounds: 最大辩论轮次（DEBATE→REWRITE 循环次数）。
        review_rounds: 交叉审查轮次（REVIEW 阶段中 ABAB 循环次数）。
        debate_rounds: 交叉辩论轮次（DEBATE 阶段中 ABAB 循环次数）。
    """

    topic: str = ""
    doc_type: str = ""
    history: list[Message] = field(default_factory=list)
    current_draft: str = ""
    round_count: int = 0
    max_rounds: int = 2
    review_rounds: int = 2
    debate_rounds: int = 2

    def add_message(
        self,
        role: Role,
        content: str,
        tag: str = "",
        sender: str = "",
    ) -> Message:
        """添加一条消息到历史记录。"""
        msg = Message(
            role=role,
            content=content,
            round_number=self.round_count,
            tag=tag,
            sender=sender,
        )
        self.history.append(msg)
        return msg

    def update_draft(self, content: str) -> None:
        """更新当前草稿。"""
        self.current_draft = content

    def increment_round(self) -> int:
        """递增轮次计数并返回新值。"""
        self.round_count += 1
        return self.round_count

    def get_history_for_llm(self, limit: int = 10, max_chars: int = 500) -> list[dict[str, str]]:
        """获取最近的历史消息，格式化为 LLM API 所需的 messages 格式。

        Args:
            limit: 最多返回的消息条数。
            max_chars: 每条消息内容的最大字符数。
        """
        recent = self.history[-limit:]
        result: list[dict[str, str]] = []
        for msg in recent:
            truncated = msg.content[:max_chars] + "..." if len(msg.content) > max_chars else msg.content
            # 优先使用 sender 标识（如 PROPOSER_A），回退到 role
            label = msg.sender.upper() if msg.sender else msg.role.value.upper()
            prefix = f"[{label}] "
            result.append({"role": "user", "content": prefix + truncated})
        return result

    def get_messages_by_tag(self, tag: str) -> list[Message]:
        """按标签筛选消息。"""
        return [m for m in self.history if m.tag == tag]

    def get_messages_by_role(self, role: Role) -> list[Message]:
        """按角色筛选消息。"""
        return [m for m in self.history if m.role == role]

    def get_messages_by_sender(self, sender: str) -> list[Message]:
        """按发送者标识筛选消息。"""
        return [m for m in self.history if m.sender == sender]

    @property
    def has_reached_max_rounds(self) -> bool:
        """是否已达到最大辩论轮次。"""
        return self.round_count >= self.max_rounds

    @property
    def context_summary(self) -> str:
        """生成当前上下文摘要，用于注入 Agent 提示。

        草稿内容由 BaseAgent.build_messages() 单独注入，此处不再重复，避免 token 浪费。
        """
        return "\n".join([
            f"主题：{self.topic}",
            f"文档类型：{self.doc_type}",
            f"当前轮次：{self.round_count}/{self.max_rounds}",
            f"审查轮次：{self.review_rounds}，辩论轮次：{self.debate_rounds}",
        ])
