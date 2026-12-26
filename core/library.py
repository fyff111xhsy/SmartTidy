"""图书馆归档模式核心模块（只读分析已有目录，优先复用，缺目录先请示）。

文件作用：
- `scan_library()`：只读扫描用户现有的“图书馆”目标目录，构建每个子目录的扩展名画像。
- `_match_existing_category()`：优先按“目录已有扩展名数量”匹配，其次按“目录名关键词”匹配。
- `generate_library_plan()`：生成归档方案；绝不改动图书馆已有文件；
  若没有合适目录，则将 `requires_new_dir=True` 且默认 `selected=False, user_approved=False`，
  确保在用户明确批准前不会擅自新建任何目录。
"""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path

from core.config import (
    DEFAULT_CATEGORIES,
    DEFAULT_EXCLUDED_DIRS,
    DUPLICATE_QUARANTINE_DIR,
)
from core.models import LibraryCategoryProfile, LibraryProfile, PlanItem, ScanResult
from core.rules import classify_by_extension, validate_target_directory

_NAME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "文档": ("文档", "资料", "论文", "课件", "学习", "课程", "笔记", "report", "doc", "study"),
    "图片": ("图片", "照片", "截图", "相册", "图像", "image", "photo", "pic"),
    "音视频": ("音视频", "视频", "音频", "录音", "电影", "音乐", "video", "audio", "media"),
    "压缩包": ("压缩", "归档", "备份", "zip", "archive", "backup"),
    "安装包": ("安装", "软件", "工具", "setup", "software", "app"),
    "代码与数据": ("代码", "项目", "源码", "数据", "code", "src", "data", "dev"),
}


def scan_library(library_dir: Path | str) -> LibraryProfile:
    """只读扫描现有“图书馆”目标目录的一级分类文件夹及其扩展名画像。"""
    root = Path(library_dir).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"目标图书馆目录不存在：{root}")
    if not root.is_dir():
        raise NotADirectoryError(f"目标图书馆路径不是文件夹：{root}")

    categories: list[LibraryCategoryProfile] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if not entry.is_dir():
            continue
        if entry.name.startswith(".") or entry.name in DEFAULT_EXCLUDED_DIRS:
            continue

        ext_counts: dict[str, int] = defaultdict(int)
        total_files = 0
        for _, dir_names, file_names in os.walk(entry):
            dir_names[:] = [d for d in dir_names if not d.startswith(".")]
            for fname in file_names:
                if fname.startswith("."):
                    continue
                ext = Path(fname).suffix.lower()
                if ext:
                    ext_counts[ext] += 1
                total_files += 1

        categories.append(
            LibraryCategoryProfile(
                name=entry.name,
                path=entry,
                extension_counts=dict(ext_counts),
                total_files=total_files,
            )
        )

    return LibraryProfile(root_dir=root, categories=categories)


def _match_existing_category(
    extension: str,
    suggested_category: str,
    profile: LibraryProfile,
) -> tuple[LibraryCategoryProfile | None, str]:
    """优先按已有目录扩展名画像匹配，其次按目录名语义关键词匹配。"""
    ext = extension.lower()

    # 1. 扩展名画像匹配（最贴合用户真实存放习惯）
    if ext:
        best_by_ext: LibraryCategoryProfile | None = None
        best_count = 0
        for cat in profile.categories:
            cnt = cat.extension_counts.get(ext, 0)
            if cnt > best_count:
                best_count = cnt
                best_by_ext = cat
        if best_by_ext is not None:
            return best_by_ext, f"匹配现有目录「{best_by_ext.name}」（内含 {best_count} 个同类 {ext} 文件）"

    # 2. 目录名语义关键词匹配
    keywords = _NAME_KEYWORDS.get(suggested_category, (suggested_category,))
    for cat in profile.categories:
        lower_name = cat.name.lower()
        if any(kw.lower() in lower_name for kw in keywords):
            return cat, f"匹配现有目录「{cat.name}」（目录名称匹配「{suggested_category}」）"

    return None, ""


def generate_library_plan(
    scan_result: ScanResult,
    library_profile: LibraryProfile,
    *,
    categories: dict[str, tuple[str, ...]] = DEFAULT_CATEGORIES,
) -> list[PlanItem]:
    """生成“图书馆归档”整理方案：绝不改动原有文件，缺失目录时默认暂停并请示用户。"""
    output_root = validate_target_directory(scan_result.root_dir, library_profile.root_dir)
    plans: list[PlanItem] = []

    for item in scan_result.files:
        if item.is_duplicate_extra:
            quarantine_dir = output_root / DUPLICATE_QUARANTINE_DIR
            needs_new = not quarantine_dir.exists()
            plans.append(
                PlanItem(
                    source_path=item.path,
                    target_path=quarantine_dir / item.name,
                    size_bytes=item.size_bytes,
                    category=DUPLICATE_QUARANTINE_DIR,
                    action="quarantine_duplicate",
                    source="rule",
                    reason=(
                        f"重复文件（组 #{item.duplicate_group_id}），图书馆暂无隔离目录，请示新建「{DUPLICATE_QUARANTINE_DIR}」"
                        if needs_new
                        else f"重复文件（组 #{item.duplicate_group_id}），移入现有隔离目录"
                    ),
                    selected=not needs_new,
                    requires_new_dir=needs_new,
                    user_approved=not needs_new,
                )
            )
            continue

        suggested_cat = classify_by_extension(item.extension, categories)
        matched_cat, match_reason = _match_existing_category(
            item.extension, suggested_cat, library_profile
        )
        if matched_cat is not None:
            plans.append(
                PlanItem(
                    source_path=item.path,
                    target_path=matched_cat.path / item.name,
                    size_bytes=item.size_bytes,
                    category=matched_cat.name,
                    action="move",
                    source="rule",
                    reason=match_reason,
                    selected=True,
                    requires_new_dir=False,
                    user_approved=True,
                )
            )
        else:
            plans.append(
                PlanItem(
                    source_path=item.path,
                    target_path=output_root / suggested_cat / item.name,
                    size_bytes=item.size_bytes,
                    category=suggested_cat,
                    action="move",
                    source="rule",
                    reason=f"图书馆暂无合适目录，请示是否新建「{suggested_cat}」",
                    selected=False,
                    requires_new_dir=True,
                    user_approved=False,
                )
            )

    return plans
