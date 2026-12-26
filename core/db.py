"""SQLite 历史批次与操作日志持久化模块。

文件作用：
- 自动建表管理 `batches`（批次摘要）和 `operations`（单文件移动明细）。
- 为“历史与撤销”页面及 `executor.undo_batch()` 提供逆序回滚数据源。
- 数据库文件默认存放在 `data/smarttidy.db`（已加入 `.gitignore`，不会上传个人路径到仓库）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from core.models import ExecutionReport


class HistoryDB:
    """轻量 SQLite 历史记录存储。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS batches (
                    batch_id TEXT PRIMARY KEY,
                    root_dir TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    total_selected INTEGER NOT NULL,
                    success_count INTEGER NOT NULL,
                    skipped_count INTEGER NOT NULL,
                    failed_count INTEGER NOT NULL,
                    is_undone INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS operations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    target_path TEXT NOT NULL,
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT DEFAULT '',
                    FOREIGN KEY (batch_id) REFERENCES batches(batch_id)
                );
                """
            )

    def save_report(self, report: ExecutionReport) -> None:
        """持久化一次执行批次及其所有操作记录。"""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO batches (
                    batch_id, root_dir, total_selected, success_count, skipped_count, failed_count
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    report.batch_id,
                    str(report.root_dir),
                    report.total_selected,
                    report.success_count,
                    report.skipped_count,
                    report.failed_count,
                ),
            )
            conn.executemany(
                """
                INSERT INTO operations (batch_id, source_path, target_path, action, status, message)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        report.batch_id,
                        rec.source_path,
                        rec.target_path,
                        rec.action,
                        rec.status,
                        rec.message,
                    )
                    for rec in report.records
                ],
            )

    def list_batches(self) -> list[dict]:
        """按时间倒序返回历史批次摘要。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM batches ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
            return [dict(row) for row in rows]

    def get_batch_operations(self, batch_id: str) -> list[dict]:
        """查询某批次的所有操作记录（逆序供 Undo 回滚）。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM operations WHERE batch_id = ? ORDER BY id DESC",
                (batch_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def mark_batch_undone(self, batch_id: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE batches SET is_undone = 1 WHERE batch_id = ?", (batch_id,))
