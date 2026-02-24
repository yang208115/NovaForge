"""过程日志与导出模块。

将辩论过程序列化为 JSON 和 Markdown 格式，便于记录和回顾。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from novaforge.core.blackboard import Blackboard


class DebateLogger:
    """辩论过程日志记录器。"""

    @staticmethod
    def export_to_json(blackboard: Blackboard, path: Path | str = "debate_log.json") -> None:
        """将辩论过程导出为 JSON 格式。

        Args:
            blackboard: 黑板实例。
            path: 输出文件路径。
        """
        path = Path(path)
        data = {
            "metadata": {
                "topic": blackboard.topic,
                "doc_type": blackboard.doc_type,
                "total_rounds": blackboard.round_count,
                "max_rounds": blackboard.max_rounds,
                "export_time": datetime.now().isoformat(),
            },
            "messages": [
                {
                    "role": msg.role.value,
                    "content": msg.content,
                    "timestamp": msg.timestamp.isoformat(),
                    "round_number": msg.round_number,
                    "tag": msg.tag,
                }
                for msg in blackboard.history
            ],
            "final_draft": blackboard.current_draft,
        }
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def export_to_markdown(blackboard: Blackboard, path: Path | str = "debate_process.md") -> None:
        """将辩论过程导出为 Markdown 格式。

        Args:
            blackboard: 黑板实例。
            path: 输出文件路径。
        """
        path = Path(path)
        lines = [
            "# 辩论过程记录",
            "",
            "## 基本信息",
            f"- **主题**：{blackboard.topic}",
            f"- **文档类型**：{blackboard.doc_type}",
            f"- **完成轮次**：{blackboard.round_count}/{blackboard.max_rounds}",
            f"- **导出时间**：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "## 辩论过程",
            "",
        ]

        # 按轮次和角色组织消息
        current_round = 0
        for msg in blackboard.history:
            if msg.role.value == "system":
                continue

            if msg.round_number != current_round:
                current_round = msg.round_number
                lines.append(f"### 第 {current_round} 轮")
                lines.append("")

            role_name = DebateLogger._get_role_display_name(msg.role.value)
            timestamp = msg.timestamp.strftime("%H:%M:%S")
            tag_str = f" ({msg.tag})" if msg.tag else ""

            lines.append(f"#### {role_name}{tag_str} - {timestamp}")
            lines.append("")
            lines.append(msg.content)
            lines.append("")

        # 添加最终文档
        lines.append("## 最终文档")
        lines.append("")
        lines.append(blackboard.current_draft)

        path.write_text("\n".join(lines), encoding="utf-8")

    @staticmethod
    def _get_role_display_name(role_value: str) -> str:
        """获取角色的显示名称。"""
        role_map = {
            "system": "系统",
            "proposer": "提案者",
            "critic": "审查者",
            "writer": "撰稿人",
        }
        return role_map.get(role_value, role_value)

    @staticmethod
    def export_summary(blackboard: Blackboard, path: Path | str = "debate_summary.md") -> None:
        """导出辩论摘要（包含所有角色的发言统计）。

        Args:
            blackboard: 黑板实例。
            path: 输出文件路径。
        """
        path = Path(path)

        # 统计数据
        role_counts = {}
        role_char_counts = {}
        for msg in blackboard.history:
            role = msg.role.value
            if role not in role_counts:
                role_counts[role] = 0
                role_char_counts[role] = 0
            role_counts[role] += 1
            role_char_counts[role] += len(msg.content)

        lines = [
            "# 辩论摘要",
            "",
            "## 基本信息",
            f"- **主题**：{blackboard.topic}",
            f"- **文档类型**：{blackboard.doc_type}",
            f"- **完成轮次**：{blackboard.round_count}/{blackboard.max_rounds}",
            f"- **最终文档字数**：{len(blackboard.current_draft)}",
            "",
            "## 参与统计",
            "",
        ]

        role_display = {
            "proposer": "提案者",
            "critic": "审查者",
            "writer": "撰稿人",
        }

        for role in ["proposer", "critic", "writer"]:
            if role in role_counts:
                count = role_counts[role]
                chars = role_char_counts[role]
                avg_len = chars // count if count > 0 else 0
                lines.append(
                    f"- **{role_display[role]}**：发言 {count} 次，"
                    f"总字数 {chars}，平均 {avg_len} 字/次"
                )

        path.write_text("\n".join(lines), encoding="utf-8")
