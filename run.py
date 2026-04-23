"""NovaForge 入口模块。

组装所有组件并启动多智能体辩论工作流。
用户交互（主题/文档类型/轮次选择）在此完成，编排器从 PROPOSAL 状态开始。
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


def run_debate(
    topic: str,
    workflow_id: str,
    max_rounds: int,
    review_rounds: int = 2,
    debate_rounds: int = 2,
) -> str:
    """以编程方式运行多智能体辩论工作流。

    Args:
        topic: 辩论主题，不能为空。
        workflow_id: 工作流 ID，对应 novaforge/workflows/*.json 中的 metadata.id。
        max_rounds: 辩论轮次（DEBATE→REWRITE 循环次数），自动限制在 1-5 之间。
        review_rounds: 交叉审查轮次（1-3），默认 2。
        debate_rounds: 交叉辩论轮次（1-3），默认 2。

    Returns:
        最终生成的文档内容字符串。

    Raises:
        ValueError: topic 为空，或未设置 OPENAI_API_KEY，或 workflow_id 不存在。
    """
    from openai import OpenAI
    from rich.console import Console

    from novaforge.core.blackboard import Blackboard, Role
    from novaforge.core.orchestrator import Orchestrator
    from novaforge.core.workflow import WorkflowRegistry
    from novaforge.roles.prompts import create_agent_configs
    from novaforge.utils.cli_ui import CliUI

    if not topic or not topic.strip():
        raise ValueError("topic 不能为空")

    load_env()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("未设置 OPENAI_API_KEY 环境变量")

    registry = WorkflowRegistry.create_default()
    workflow = registry.get(workflow_id)  # KeyError → workflow_id 不存在

    client_kwargs: dict[str, str] = {"api_key": api_key}
    base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
    if base_url:
        client_kwargs["base_url"] = base_url
    client = OpenAI(**client_kwargs)

    console = Console()
    ui = CliUI(console=console, doc_types=registry.available_names)

    agent_configs = create_agent_configs(workflow=workflow)
    clamped_rounds = max(1, min(5, max_rounds))
    clamped_review = max(1, min(3, review_rounds))
    clamped_debate = max(1, min(3, debate_rounds))
    blackboard = Blackboard(
        topic=topic.strip(),
        doc_type=workflow.metadata.name,
        max_rounds=clamped_rounds,
        review_rounds=clamped_review,
        debate_rounds=clamped_debate,
    )

    blackboard.add_message(
        Role.SYSTEM,
        f"辩论开始。主题：{topic}，文档类型：{workflow.metadata.name}，"
        f"最大轮次：{clamped_rounds}，审查轮次：{clamped_review}，辩论轮次：{clamped_debate}",
        tag="system",
    )

    orchestrator = Orchestrator(
        client=client,
        agent_configs=agent_configs,
        blackboard=blackboard,
        ui=ui,
        workflow=workflow,
    )

    return orchestrator.run_workflow()


def main() -> None:
    """主入口函数。"""
    from openai import OpenAI
    from rich.console import Console

    from novaforge.core.blackboard import Blackboard, Role
    from novaforge.core.orchestrator import Orchestrator
    from novaforge.core.workflow import WorkflowRegistry
    from novaforge.roles.prompts import create_agent_configs
    from novaforge.utils.cli_ui import CliUI

    load_env()
    api_key = validate_env()

    # 加载工作流注册中心（内置 + 用户自定义目录）
    extra_dirs: list[Path] = []
    custom_dir = os.environ.get("NOVAFORGE_WORKFLOW_DIR", "").strip()
    if custom_dir:
        extra_dirs.append(Path(custom_dir))
    registry = WorkflowRegistry.create_default(extra_dirs=extra_dirs)

    console = Console()
    ui = CliUI(console=console, doc_types=registry.available_names)
    ui.show_banner()

    # 收集用户输入（五元组）
    topic, doc_type_name, max_rounds, review_rounds, debate_rounds = ui.get_user_input()

    # 查找对应的工作流定义
    workflow = registry.get_by_name(doc_type_name)

    # 创建 OpenAI client（支持自定义 base_url）
    client_kwargs: dict[str, str] = {"api_key": api_key}
    base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
    if base_url:
        client_kwargs["base_url"] = base_url
    client = OpenAI(**client_kwargs)

    # 组装组件
    agent_configs = create_agent_configs(workflow=workflow)
    blackboard = Blackboard(
        topic=topic,
        doc_type=doc_type_name,
        max_rounds=max_rounds,
        review_rounds=review_rounds,
        debate_rounds=debate_rounds,
    )

    # 显示配置摘要
    ui.show_config_summary(blackboard)
    blackboard.add_message(
        Role.SYSTEM,
        f"辩论开始。主题：{topic}，文档类型：{doc_type_name}，"
        f"最大轮次：{max_rounds}，审查轮次：{review_rounds}，辩论轮次：{debate_rounds}",
        tag="system",
    )

    orchestrator = Orchestrator(
        client=client,
        agent_configs=agent_configs,
        blackboard=blackboard,
        ui=ui,
        workflow=workflow,
    )

    # 启动工作流（从 PROPOSAL 开始）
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
