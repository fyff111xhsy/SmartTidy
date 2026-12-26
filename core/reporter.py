"""整理报告导出模块。

文件作用：
- 将 `ExecutionReport` 导出为便于归档与验收的 CSV（UTF-8-SIG，Excel 打开不乱码）或 Markdown 报告。
- 在每次整理执行结束后由 UI 层自动调用生成批次报告到 `data/` 目录。
"""

from __future__ import annotations

import csv
from pathlib import Path

from core.models import ExecutionReport


def export_csv_report(report: ExecutionReport, output_path: Path) -> Path:
    """将执行结果导出为 UTF-8-SIG 编码的 CSV（Excel 双击不乱码）。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["原路径", "目标路径", "动作", "状态", "说明"])
        for rec in report.records:
            writer.writerow([rec.source_path, rec.target_path, rec.action, rec.status, rec.message])
    return output_path


def export_markdown_report(report: ExecutionReport, output_path: Path) -> Path:
    """将执行结果导出为简洁的 Markdown 报告。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# SmartTidy 整理报告（批次 `{report.batch_id}`）",
        "",
        f"- **目标目录**：`{report.root_dir}`",
        f"- **计划执行**：{report.total_selected} 项",
        f"- **成功**：{report.success_count} 项 | **跳过**：{report.skipped_count} 项 | **失败**：{report.failed_count} 项",
        "",
        "## 明细记录",
        "",
        "| 状态 | 动作 | 原路径 | 目标路径 | 说明 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for rec in report.records:
        lines.append(
            f"| {rec.status} | {rec.action} | `{rec.source_path}` | `{rec.target_path}` | {rec.message} |"
        )
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path
