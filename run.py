"""NovaForge 入口模块。

组装所有组件并启动多智能体辩论工作流。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def load_env() -> None:
    """加载 .env 文件（python-dotenv 可选）。"""
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def validate_env() -> str:
    """检查 OPENAI_API_KEY 是否已设置。

    Returns:
        API 密钥字符串。
    """
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        print(
            "错误：未设置 OPENAI_API_KEY 环境变量。\n\n"
            "请执行以下步骤：\n"
            "  1. 复制 .env.example 为 .env\n"
            "  2. 填入你的 OpenAI API Key\n"
            "  3. 重新运行 python run.py\n\n"
            "或直接设置环境变量：\n"
            "  export OPENAI_API_KEY=sk-your-key-here",
        )
        sys.exit(1)
    return api_key


def main() -> None:
    """主入口函数。"""
    from openai import OpenAI
    from rich.console import Console

    from novaforge.core.blackboard import Blackboard
    from novaforge.core.orchestrator import Orchestrator
    from novaforge.roles.prompts import create_agent_configs
    from novaforge.utils.cli_ui import CliUI

    load_env()
    api_key = validate_env()

    console = Console()
    ui = CliUI(console=console)
    ui.show_banner()

    # 创建 OpenAI client（支持自定义 base_url）
    client_kwargs: dict[str, str] = {"api_key": api_key}
    base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
    if base_url:
        client_kwargs["base_url"] = base_url
    client = OpenAI(**client_kwargs)

    # 组装组件
    agent_configs = create_agent_configs()
    blackboard = Blackboard()
    orchestrator = Orchestrator(
        client=client,
        agent_configs=agent_configs,
        blackboard=blackboard,
        ui=ui,
    )

    # 启动工作流
    final_doc = orchestrator.run_workflow()

    # 保存输出文件和辩论过程
    from novaforge.utils.logger import DebateLogger

    output_path = Path("output_plan.md")
    output_path.write_text(final_doc, encoding="utf-8")
    ui.show_save_success(str(output_path))

    # 保存辩论过程
    DebateLogger.export_to_json(blackboard, "debate_log.json")
    DebateLogger.export_to_markdown(blackboard, "debate_process.md")
    DebateLogger.export_summary(blackboard, "debate_summary.md")

    ui.show_info("辩论过程已保存至：debate_log.json / debate_process.md / debate_summary.md")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n用户中断，退出。")
        sys.exit(130)
    except Exception as e:
        from rich.console import Console
        from rich.panel import Panel
        from rich.text import Text

        console = Console()
        panel = Panel(
            Text(f"程序异常退出：{e}", style="bold white"),
            title="错误",
            border_style="red",
        )
        console.print(panel)
        sys.exit(1)
