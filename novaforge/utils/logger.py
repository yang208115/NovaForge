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
                "review_rounds": blackboard.review_rounds,
                "debate_rounds": blackboard.debate_rounds,
                "export_time": datetime.now().isoformat(),
            },
            "messages": [
                {
                    "role": msg.role.value,
                    "sender": msg.sender,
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
            f"- **交叉审查轮次**：{blackboard.review_rounds}",
            f"- **交叉辩论轮次**：{blackboard.debate_rounds}",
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

            display_name = DebateLogger._get_role_display_name(msg.role.value, msg.sender)
            timestamp = msg.timestamp.strftime("%H:%M:%S")
            tag_str = f" ({msg.tag})" if msg.tag else ""

            lines.append(f"#### {display_name}{tag_str} - {timestamp}")
            lines.append("")
            lines.append(msg.content)
            lines.append("")

        # 添加最终文档
        lines.append("## 最终文档")
        lines.append("")
        lines.append(blackboard.current_draft)

        path.write_text("\n".join(lines), encoding="utf-8")

    @staticmethod
    def _get_role_display_name(role_value: str, sender: str = "") -> str:
        """获取角色的显示名称，优先使用 sender 标识。"""
        if sender:
            sender_map = {
                "proposer_a": "提案者 A",
                "proposer_b": "提案者 B",
                "critic_a": "审查者 A",
                "critic_b": "审查者 B",
                "writer": "撰稿人",
            }
            return sender_map.get(sender, sender)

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

        # 按 sender 维度统计
        sender_counts: dict[str, int] = {}
        sender_char_counts: dict[str, int] = {}
        for msg in blackboard.history:
            key = msg.sender if msg.sender else msg.role.value
            if key not in sender_counts:
                sender_counts[key] = 0
                sender_char_counts[key] = 0
            sender_counts[key] += 1
            sender_char_counts[key] += len(msg.content)

        lines = [
            "# 辩论摘要",
            "",
            "## 基本信息",
            f"- **主题**：{blackboard.topic}",
            f"- **文档类型**：{blackboard.doc_type}",
            f"- **完成轮次**：{blackboard.round_count}/{blackboard.max_rounds}",
            f"- **交叉审查轮次**：{blackboard.review_rounds}",
            f"- **交叉辩论轮次**：{blackboard.debate_rounds}",
            f"- **最终文档字数**：{len(blackboard.current_draft)}",
            "",
            "## 参与统计",
            "",
        ]

        sender_display = {
            "proposer_a": "提案者 A",
            "proposer_b": "提案者 B",
            "critic_a": "审查者 A",
            "critic_b": "审查者 B",
            "writer": "撰稿人",
        }

        for sender_key in ["proposer_a", "proposer_b", "critic_a", "critic_b", "writer"]:
            if sender_key in sender_counts:
                count = sender_counts[sender_key]
                chars = sender_char_counts[sender_key]
                avg_len = chars // count if count > 0 else 0
                display = sender_display.get(sender_key, sender_key)
                lines.append(
                    f"- **{display}**：发言 {count} 次，"
                    f"总字数 {chars}，平均 {avg_len} 字/次"
                )

        path.write_text("\n".join(lines), encoding="utf-8")
