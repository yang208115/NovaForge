"""CLI 界面模块。

封装所有基于 rich 的终端 UI 操作：横幅、用户输入、状态转换、流式渲染等。
"""

from __future__ import annotations

from collections.abc import Generator
from typing import TYPE_CHECKING

from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import IntPrompt, Prompt
from rich.rule import Rule
from rich.text import Text

if TYPE_CHECKING:
    from novaforge.core.blackboard import Blackboard

# 颜色方案
COLOR_SYSTEM = "yellow"
COLOR_BANNER = "magenta"
COLOR_ERROR = "red"
COLOR_SUCCESS = "cyan"

BANNER_TEXT = r"""
 _   _                  _____
| \ | |                |  ___|
|  \| | _____   ____ _ | |__ ___  _ __ __ _  ___
| . ` |/ _ \ \ / / _` ||  __/ _ \| '__/ _` |/ _ \
| |\  | (_) \ V / (_| || | | (_) | | | (_| |  __/
\_| \_/\___/ \_/ \__,_|\_|  \___/|_|  \__, |\___|
                                       __/ |
                                      |___/
"""


class CliUI:
    """终端 UI 控制器，封装所有与用户的交互逻辑。

    Attributes:
        console: Rich Console 实例。
        doc_types: 可用的文档类型名称列表（由外部注入）。
    """

    def __init__(
        self,
        console: Console | None = None,
        doc_types: list[str] | None = None,
    ) -> None:
        self.console = console or Console()
        self.doc_types = doc_types or []

    def show_banner(self) -> None:
        """显示启动横幅。"""
        banner = Text(BANNER_TEXT, style=f"bold {COLOR_BANNER}")
        self.console.print(banner)
        self.console.print(
            Text("多智能体协作与辩论系统", style=f"bold {COLOR_BANNER}", justify="center"),
        )
        self.console.print()

    def get_user_input(self) -> tuple[str, str, int, int, int]:
        """交互式收集用户输入。

        Returns:
            (主题, 文档类型, 辩论轮次, 审查轮次, 辩论轮次) 五元组。
        """
        self.console.print(Rule("配置辩论参数", style=COLOR_SYSTEM))
        self.console.print()

        # 收集主题（空值校验）
        while True:
            topic = Prompt.ask(
                "[bold yellow]请输入文档主题[/]",
                console=self.console,
            ).strip()
            if topic:
                break
            self.console.print("[red]主题不能为空，请重新输入。[/]")

        # 收集文档类型
        self.console.print()
        for i, dt in enumerate(self.doc_types, 1):
            self.console.print(f"  [cyan]{i}.[/] {dt}")
        self.console.print()

        choice = IntPrompt.ask(
            "[bold yellow]选择文档类型（输入编号）[/]",
            choices=[str(i) for i in range(1, len(self.doc_types) + 1)],
            default="1",
            console=self.console,
        )
        doc_type = self.doc_types[choice - 1]

        # 收集辩论轮次（DEBATE→REWRITE 循环次数）
        self.console.print()
        max_rounds = IntPrompt.ask(
            "[bold yellow]辩论轮次（1-5，DEBATE→REWRITE 循环次数）[/]",
            default=2,
            console=self.console,
        )
        max_rounds = max(1, min(5, max_rounds))

        # 收集审查轮次（REVIEW 阶段 ABAB 循环次数）
        self.console.print()
        review_rounds = IntPrompt.ask(
            "[bold yellow]交叉审查轮次（1-3）[/]",
            default=2,
            console=self.console,
        )
        review_rounds = max(1, min(3, review_rounds))

        # 收集辩论轮次（DEBATE 阶段 ABAB 循环次数）
        self.console.print()
        debate_rounds = IntPrompt.ask(
            "[bold yellow]交叉辩论轮次（1-3）[/]",
            default=2,
            console=self.console,
        )
        debate_rounds = max(1, min(3, debate_rounds))

        return topic, doc_type, max_rounds, review_rounds, debate_rounds

    def show_config_summary(self, blackboard: Blackboard) -> None:
        """显示配置摘要面板。"""
        content = (
            f"[bold]主题：[/] {blackboard.topic}\n"
            f"[bold]文档类型：[/] {blackboard.doc_type}\n"
            f"[bold]辩论轮次：[/] {blackboard.max_rounds}\n"
            f"[bold]交叉审查轮次：[/] {blackboard.review_rounds}\n"
            f"[bold]交叉辩论轮次：[/] {blackboard.debate_rounds}"
        )
        panel = Panel(
            content,
            title="辩论配置",
            border_style=COLOR_SUCCESS,
            expand=False,
        )
        self.console.print()
        self.console.print(panel)
        self.console.print()

    def show_transition(self, state_name: str) -> None:
        """显示状态转换分隔线。"""
        self.console.print()
        self.console.print(Rule(f"阶段：{state_name}", style=COLOR_SYSTEM))
        self.console.print()

    def show_agent_thinking(self, agent_name: str, color: str) -> None:
        """显示 Agent 正在思考的提示。"""
        self.console.print(f"[{color} bold]{agent_name}[/] 正在思考…")

    def stream_agent_output(
        self,
        stream: Generator[str, None, None],
        agent_name: str,
        color: str,
    ) -> str:
        """流式渲染 Agent 输出。

        使用 rich.Live + Panel + Markdown 实时显示生成内容。

        Args:
            stream: 文本片段生成器。
            agent_name: Agent 显示名称。
            color: 面板边框颜色。

        Returns:
            完整的输出文本。
        """
        full_text = ""

        with Live(
            Panel(Markdown(""), title=agent_name, border_style=color),
            console=self.console,
            refresh_per_second=10,
        ) as live:
            for chunk in stream:
                full_text += chunk
                live.update(
                    Panel(
                        Markdown(full_text),
                        title=agent_name,
                        border_style=color,
                    ),
                )

        return full_text

    def show_final_document(self, content: str) -> None:
        """渲染最终文档。"""
        self.console.print()
        self.console.print(Rule("最终文档", style=COLOR_SUCCESS))
        self.console.print()
        panel = Panel(
            Markdown(content),
            title="最终输出",
            border_style=COLOR_SUCCESS,
            padding=(1, 2),
        )
        self.console.print(panel)

    def show_error(self, message: str) -> None:
        """显示错误面板。"""
        panel = Panel(
            Text(message, style="bold white"),
            title="错误",
            border_style=COLOR_ERROR,
        )
        self.console.print(panel)

    def show_info(self, message: str) -> None:
        """显示普通信息。"""
        self.console.print(f"[{COLOR_SYSTEM}]{message}[/]")

    def show_save_success(self, path: str) -> None:
        """显示文件保存成功提示。"""
        self.console.print(f"\n[{COLOR_SUCCESS} bold]文档已保存至：[/] {path}")
