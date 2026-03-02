"""Agent 基类模块。

通过依赖注入 OpenAI client 和 AgentConfig，统一驱动不同角色的 LLM 调用。
角色差异完全由 AgentConfig.system_prompt 决定，不创建子类。
"""

from __future__ import annotations

from collections.abc import Generator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openai import OpenAI

    from novaforge.core.blackboard import Blackboard
    from novaforge.roles.prompts import AgentConfig


class BaseAgent:
    """通用智能体，通过配置区分角色行为。

    Attributes:
        client: OpenAI API 客户端（依赖注入）。
        config: 角色配置（提示词、模型、温度等）。
    """

    def __init__(self, client: OpenAI, config: AgentConfig) -> None:
        self.client = client
        self.config = config

    def build_messages(
        self,
        blackboard: Blackboard,
        extra_instruction: str = "",
    ) -> list[dict[str, str]]:
        """构造发送给 LLM API 的消息列表。

        结构：system_prompt → 上下文摘要 → 当前草稿 → 近期历史 → 额外指令。
        除 system 外统一用 "role": "user" 注入上下文，因为每个 Agent 是独立对话。

        Args:
            blackboard: 共享黑板实例。
            extra_instruction: 本次调用的额外指令。
        """
        messages: list[dict[str, str]] = [
            {"role": "system", "content": self.config.system_prompt},
        ]

        # 注入上下文摘要
        messages.append({
            "role": "user",
            "content": f"【当前上下文】\n{blackboard.context_summary}",
        })

        # 注入当前草稿（如果存在）
        if blackboard.current_draft:
            draft_text = blackboard.current_draft
            if len(draft_text) > 3000:
                draft_text = draft_text[:3000] + "\n\n…（草稿已截断，请基于以上内容工作）"
            messages.append({
                "role": "user",
                "content": f"【当前草稿全文】\n{draft_text}",
            })

        # 注入近期历史（最近 10 条，每条截断 500 字符）
        history_msgs = blackboard.get_history_for_llm(limit=10, max_chars=500)
        if history_msgs:
            messages.extend(history_msgs)

        # 注入额外指令
        if extra_instruction:
            messages.append({
                "role": "user",
                "content": extra_instruction,
            })

        return messages

    def run(
        self,
        blackboard: Blackboard,
        extra_instruction: str = "",
    ) -> str:
        """非流式调用 LLM，返回完整文本。

        依赖 openai SDK 内建重试（默认 2 次），不自行实现重试。
        """
        messages = self.build_messages(blackboard, extra_instruction)
        response = self.client.chat.completions.create(
            model=self.config.model,
            messages=messages,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )
        return response.choices[0].message.content or ""

    def run_stream(
        self,
        blackboard: Blackboard,
        extra_instruction: str = "",
    ) -> Generator[str, None, None]:
        """流式调用 LLM，逐块返回文本。

        Yields:
            每个 chunk 的文本片段。
        """
        messages = self.build_messages(blackboard, extra_instruction)
        stream = self.client.chat.completions.create(
            model=self.config.model,
            messages=messages,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            stream=True,
        )
        for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content
