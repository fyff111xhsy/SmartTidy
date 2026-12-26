"""安全文件执行器与一键撤销（Undo）引擎。

文件作用：
- `resolve_conflict_path()`：目标目录若已存在同名文件，自动追加 ` (1)`、` (2)` 后缀，绝不覆盖。
- `execute_plan()`：逐条执行用户勾选的整理方案，硬拦截“需新建目录但未获批准”的项，捕获权限/占用异常并记录日志。
- `undo_batch()`：按数据库记录逆序把文件还原回原路径，若原位已有新文件则跳过保护，并尝试清理产生的空目录。
"""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Callable
from pathlib import Path

from core.db import HistoryDB
from core.models import ExecutionReport, OperationRecord, PlanItem


def resolve_conflict_path(target_path: Path) -> Path:
    """若目标路径已存在，自动追加 ` (1)`、` (2)` 后缀，绝不覆盖已有文件。"""
    if not target_path.exists():
        return target_path
    stem = target_path.stem
    suffix = target_path.suffix
    parent = target_path.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def execute_plan(
    root_dir: Path,
    plans: list[PlanItem],
    db: HistoryDB | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
) -> ExecutionReport:
    """安全执行用户勾选的整理方案，并将结果写入日志数据库。"""
    selected = [p for p in plans if p.selected and p.action != "skip"]
    batch_id = uuid.uuid4().hex[:12]
    records: list[OperationRecord] = []
    success_count = 0
    skipped_count = 0
    failed_count = 0

    total = len(selected)
    for idx, plan in enumerate(selected, start=1):
        if on_progress:
            on_progress(idx, total, f"正在处理：{plan.source_path.name}")

        if plan.requires_new_dir and not plan.user_approved:
            skipped_count += 1
            records.append(
                OperationRecord(
                    source_path=str(plan.source_path),
                    target_path=str(plan.target_path),
                    action=plan.action,
                    status="skipped",
                    message="需新建目录，但用户尚未批准，已安全跳过",
                )
            )
            continue

        if not plan.source_path.exists():
            skipped_count += 1
            records.append(
                OperationRecord(
                    source_path=str(plan.source_path),
                    target_path=str(plan.target_path),
                    action=plan.action,
                    status="skipped",
                    message="源文件已不存在",
                )
            )
            continue

        try:
            final_target = resolve_conflict_path(plan.target_path)
            final_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(plan.source_path), str(final_target))
            success_count += 1
            records.append(
                OperationRecord(
                    source_path=str(plan.source_path),
                    target_path=str(final_target),
                    action=plan.action,
                    status="success",
                    message="已安全移动" if final_target == plan.target_path else "目标重名，已自动重命名移动",
                )
            )
        except OSError as exc:
            failed_count += 1
            records.append(
                OperationRecord(
                    source_path=str(plan.source_path),
                    target_path=str(plan.target_path),
                    action=plan.action,
                    status="failed",
                    message=str(exc),
                )
            )

    report = ExecutionReport(
        batch_id=batch_id,
        root_dir=root_dir,
        total_selected=total,
        success_count=success_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        records=records,
    )
    if db is not None:
        db.save_report(report)
    return report


def undo_batch(batch_id: str, db: HistoryDB) -> dict[str, int]:
    """按逆序撤销指定批次的成功操作，并清理产生的空目录。"""
    operations = db.get_batch_operations(batch_id)
    restored = 0
    conflicts = 0
    missing = 0
    candidate_dirs: set[Path] = set()

    for op in operations:
        if op["status"] != "success":
            continue
        old_path = Path(op["source_path"])
        moved_path = Path(op["target_path"])
        if not moved_path.exists():
            missing += 1
            continue
        if old_path.exists():
            conflicts += 1
            continue
        old_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(moved_path), str(old_path))
        candidate_dirs.add(moved_path.parent)
        restored += 1

    # 尝试清理已经为空的新建分类目录
    for folder in sorted(candidate_dirs, key=lambda p: len(p.parts), reverse=True):
        try:
            if folder.exists() and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass

    if conflicts == 0 and missing == 0:
        db.mark_batch_undone(batch_id)

    return {"restored": restored, "conflicts": conflicts, "missing": missing}
