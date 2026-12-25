"""SmartTidy 核心流程冒烟与安全回滚单元测试。"""

from __future__ import annotations

from pathlib import Path

from core.ai_planner import enhance_plan_with_ai
from core.config import AppConfig
from core.db import HistoryDB
from core.executor import execute_plan, resolve_conflict_path, undo_batch
from core.rules import classify_by_extension, generate_rule_plan
from core.scanner import scan_directory


def test_classify_by_extension() -> None:
    assert classify_by_extension(".pdf") == "文档"
    assert classify_by_extension(".PNG") == "图片"
    assert classify_by_extension(".py") == "代码与数据"
    assert classify_by_extension(".unknown") == "其他"


def test_duplicate_detection_ignores_same_size_different_content(tmp_path: Path) -> None:
    (tmp_path / "dup1.pdf").write_bytes(b"same-content-123")
    (tmp_path / "dup2.pdf").write_bytes(b"same-content-123")
    (tmp_path / "diff_a.txt").write_bytes(b"123456")
    (tmp_path / "diff_b.txt").write_bytes(b"abcdef")

    result = scan_directory(tmp_path)
    assert result.total_files == 4
    assert len(result.duplicate_groups) == 1
    dup_names = sorted(item.name for item in next(iter(result.duplicate_groups.values())))
    assert dup_names == ["dup1.pdf", "dup2.pdf"]


def test_conflict_rename_never_overwrites(tmp_path: Path) -> None:
    existing = tmp_path / "note.txt"
    existing.write_text("old", encoding="utf-8")

    candidate = resolve_conflict_path(existing)
    assert candidate.name == "note (1).txt"


def test_execute_and_undo_roundtrip(tmp_path: Path) -> None:
    work = tmp_path / "messy"
    work.mkdir()
    doc = work / "report.pdf"
    img = work / "pic.png"
    doc.write_bytes(b"pdf-data")
    img.write_bytes(b"png-data")

    db = HistoryDB(tmp_path / "test.db")
    scan = scan_directory(work)
    plans = generate_rule_plan(scan, mode="type")
    report = execute_plan(work, plans, db=db)

    assert report.success_count == 2
    assert report.failed_count == 0
    assert (work / "文档" / "report.pdf").exists()
    assert (work / "图片" / "pic.png").exists()

    undo_res = undo_batch(report.batch_id, db)
    assert undo_res["restored"] == 2
    assert undo_res["conflicts"] == 0
    assert doc.exists()
    assert img.exists()
    assert not (work / "文档").exists()


def test_ai_planner_falls_back_in_mock_mode(tmp_path: Path) -> None:
    work = tmp_path / "mock"
    work.mkdir()
    (work / "a.pdf").write_bytes(b"data")
    scan = scan_directory(work)
    plans = generate_rule_plan(scan, mode="type")

    cfg = AppConfig(
        mock_mode=True,
        ai_api_key="",
        ai_base_url="https://api.deepseek.com",
        ai_model="deepseek-chat",
        ai_timeout_seconds=5,
        data_dir=tmp_path,
    )
    res = enhance_plan_with_ai(plans, cfg)
    assert res.used_ai is False
    assert "Mock" in res.notice
