"""目录扫描、文件统计与重复文件检测模块。

文件作用：
- 只读遍历目标目录，收集所有非隐藏/非排除目录的文件元信息并统计扩展名分布。
- 重复检测采用两阶段优化策略：
  1. 先按 `size_bytes` 分组（不同大小绝不可能是重复文件，避免无意义的磁盘读取）；
  2. 仅对大小完全一致的候选文件流式计算 SHA-256，防止“大小相同但内容不同”的误判。
- 默认保留同组中修改时间最早的一份，其余标记 `is_duplicate_extra=True`。
"""

from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from pathlib import Path

from core.config import DEFAULT_EXCLUDED_DIRS
from core.models import FileItem, ScanResult

_HASH_CHUNK_SIZE = 1024 * 1024  # 1 MB


def compute_sha256(file_path: Path) -> str:
    """流式计算文件的 SHA-256 哈希值。"""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        while chunk := fh.read(_HASH_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def scan_directory(
    root_dir: Path | str,
    *,
    include_subdirs: bool = True,
    detect_duplicates: bool = True,
    excluded_dirs: frozenset[str] = DEFAULT_EXCLUDED_DIRS,
) -> ScanResult:
    """扫描目标文件夹并返回结构化统计结果。"""
    root = Path(root_dir).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"目录不存在：{root}")
    if not root.is_dir():
        raise NotADirectoryError(f"路径不是文件夹：{root}")

    files: list[FileItem] = []
    ext_counts: dict[str, int] = defaultdict(int)
    errors: list[str] = []
    total_size = 0

    for current_root, dir_names, file_names in os.walk(root):
        dir_names[:] = [
            d for d in dir_names if d not in excluded_dirs and not d.startswith(".")
        ]
        if not include_subdirs:
            dir_names[:] = []

        for fname in file_names:
            if fname.startswith("."):
                continue
            fpath = Path(current_root) / fname
            try:
                stat = fpath.stat()
            except OSError as exc:
                errors.append(f"无法读取 {fpath}: {exc}")
                continue

            ext = fpath.suffix.lower()
            item = FileItem(
                path=fpath,
                name=fname,
                extension=ext,
                size_bytes=stat.st_size,
                modified_ts=stat.st_mtime,
            )
            files.append(item)
            ext_counts[ext or "(无扩展名)"] += 1
            total_size += stat.st_size

    duplicate_groups: dict[int, list[FileItem]] = {}
    reclaimable_bytes = 0

    if detect_duplicates:
        by_size: dict[int, list[FileItem]] = defaultdict(list)
        for item in files:
            if item.size_bytes > 0:
                by_size[item.size_bytes].append(item)

        group_id = 1
        for candidates in by_size.values():
            if len(candidates) < 2:
                continue
            by_hash: dict[str, list[FileItem]] = defaultdict(list)
            for item in candidates:
                try:
                    item.sha256 = compute_sha256(item.path)
                    by_hash[item.sha256].append(item)
                except OSError as exc:
                    errors.append(f"无法计算哈希 {item.path}: {exc}")

            for group in by_hash.values():
                if len(group) < 2:
                    continue
                # 默认保留最早修改的一份，其余标记为重复冗余
                group.sort(key=lambda x: x.modified_ts)
                for idx, item in enumerate(group):
                    item.duplicate_group_id = group_id
                    if idx > 0:
                        item.is_duplicate_extra = True
                        reclaimable_bytes += item.size_bytes
                duplicate_groups[group_id] = group
                group_id += 1

    return ScanResult(
        root_dir=root,
        total_files=len(files),
        total_size_bytes=total_size,
        files=files,
        extension_counts=dict(sorted(ext_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        duplicate_groups=duplicate_groups,
        reclaimable_bytes=reclaimable_bytes,
        errors=errors,
    )
