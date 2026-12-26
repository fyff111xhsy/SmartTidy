"""跨模块共享的数据模型契约（core 与 ui 之间的“数据接口说明书”）。

文件作用：
- 使用标准库 `dataclass(slots=True)` 定义所有核心数据结构，降低内存占用并避免拼错字段名。
- 成员 A（core）与成员 B（ui）只需遵守这里的字段约定，即可并行开发、互不阻塞。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

ActionType = Literal["move", "rename", "quarantine_duplicate", "skip"]
PlanSource = Literal["rule", "ai", "mock_fallback", "manual"]
ExecutionStatus = Literal["success", "skipped", "failed", "undone", "undo_conflict"]


@dataclass(slots=True)
class FileItem:
    """扫描到的单个文件元信息。"""

    path: Path
    name: str
    extension: str  # 小写，含点号（如 '.pdf'），无后缀为空字符串
    size_bytes: int
    modified_ts: float
    sha256: str | None = None
    duplicate_group_id: int | None = None
    is_duplicate_extra: bool = False


@dataclass(slots=True)
class ScanResult:
    """一次目录扫描的汇总结果。"""

    root_dir: Path
    total_files: int
    total_size_bytes: int
    files: list[FileItem] = field(default_factory=list)
    extension_counts: dict[str, int] = field(default_factory=dict)
    duplicate_groups: dict[int, list[FileItem]] = field(default_factory=dict)
    reclaimable_bytes: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PlanItem:
    """待预览/待执行的单条整理建议。"""

    source_path: Path
    target_path: Path
    size_bytes: int
    category: str
    action: ActionType
    source: PlanSource
    reason: str = ""
    selected: bool = True
    requires_new_dir: bool = False
    user_approved: bool = True


@dataclass(slots=True)
class LibraryCategoryProfile:
    """图书馆中单个已有目录的扩展名画像（只读分析）。"""

    name: str
    path: Path
    extension_counts: dict[str, int] = field(default_factory=dict)
    total_files: int = 0


@dataclass(slots=True)
class LibraryProfile:
    """现有“图书馆”目标目录的只读结构画像。"""

    root_dir: Path
    categories: list[LibraryCategoryProfile] = field(default_factory=list)


@dataclass(slots=True)
class OperationRecord:
    """执行日志单条记录，用于持久化与一键撤销。"""

    source_path: str
    target_path: str
    action: ActionType
    status: ExecutionStatus
    message: str = ""


@dataclass(slots=True)
class ExecutionReport:
    """一次整理批次的执行结果汇总。"""

    batch_id: str
    root_dir: Path
    total_selected: int
    success_count: int
    skipped_count: int
    failed_count: int
    records: list[OperationRecord] = field(default_factory=list)
