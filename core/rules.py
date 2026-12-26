"""本地规则分类引擎与目标目录安全校验模块。

文件作用：
- 完全离线地根据文件扩展名与修改月份生成整理建议（支持 `type` / `month` / `hybrid` 三种模式）。
- 提供 `validate_target_directory()` 防止用户把输出目录选在源目录内部导致递归循环移动。
- 支持将文件整理到“原地”或任意外部“目标存放位置”。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from core.config import DEFAULT_CATEGORIES, DUPLICATE_QUARANTINE_DIR, OTHER_CATEGORY
from core.models import FileItem, PlanItem, ScanResult

OrganizeMode = Literal["type", "month", "hybrid"]


def classify_by_extension(
    extension: str,
    categories: dict[str, tuple[str, ...]] = DEFAULT_CATEGORIES,
) -> str:
    """根据文件扩展名返回所属分类名称。"""
    ext = extension.lower()
    for category, extensions in categories.items():
        if ext in extensions:
            return category
    return OTHER_CATEGORY


def _build_target_path(
    root_dir: Path,
    item: FileItem,
    category: str,
    mode: OrganizeMode,
) -> Path:
    if item.is_duplicate_extra:
        return root_dir / DUPLICATE_QUARANTINE_DIR / item.name

    month_folder = datetime.fromtimestamp(item.modified_ts).strftime("%Y-%m")
    if mode == "type":
        return root_dir / category / item.name
    if mode == "month":
        return root_dir / month_folder / item.name
    return root_dir / category / month_folder / item.name


def validate_target_directory(source_root: Path, target_root: Path | None) -> Path:
    """校验整理目标目录是否安全（防止目标目录嵌套在源目录内部造成循环）。"""
    src = source_root.expanduser().resolve()
    if target_root is None:
        return src
    dst = target_root.expanduser().resolve()
    if dst == src:
        return src
    try:
        dst.relative_to(src)
    except ValueError:
        return dst
    raise ValueError(f"目标存放目录不能位于源目录内部：{dst}")


def generate_rule_plan(
    scan_result: ScanResult,
    *,
    mode: OrganizeMode = "type",
    categories: dict[str, tuple[str, ...]] = DEFAULT_CATEGORIES,
    target_root: Path | None = None,
) -> list[PlanItem]:
    """根据本地规则生成待预览的整理方案（支持指定外部目标目录）。"""
    output_root = validate_target_directory(scan_result.root_dir, target_root)
    plans: list[PlanItem] = []
    for item in scan_result.files:
        if item.is_duplicate_extra:
            target = _build_target_path(output_root, item, DUPLICATE_QUARANTINE_DIR, mode)
            plans.append(
                PlanItem(
                    source_path=item.path,
                    target_path=target,
                    size_bytes=item.size_bytes,
                    category=DUPLICATE_QUARANTINE_DIR,
                    action="quarantine_duplicate",
                    source="rule",
                    reason=f"重复文件（组 #{item.duplicate_group_id}），移入隔离区待确认",
                )
            )
            continue

        category = classify_by_extension(item.extension, categories)
        target = _build_target_path(output_root, item, category, mode)
        if target.resolve() == item.path.resolve():
            continue

        plans.append(
            PlanItem(
                source_path=item.path,
                target_path=target,
                size_bytes=item.size_bytes,
                category=category,
                action="move",
                source="rule",
                reason=f"按{mode}规则归类到「{category}」",
            )
        )
    return plans
