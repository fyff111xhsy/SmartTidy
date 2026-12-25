"""v1.1 迭代测试：自定义目标目录与图书馆归档模式。"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.db import HistoryDB
from core.executor import execute_plan, undo_batch
from core.library import generate_library_plan, scan_library
from core.rules import generate_rule_plan, validate_target_directory
from core.scanner import scan_directory


def test_validate_target_directory_blocks_nested_target(tmp_path: Path) -> None:
    src = tmp_path / "src"
    nested = src / "sub" / "out"
    nested.mkdir(parents=True)
    with pytest.raises(ValueError, match="不能位于源目录内部"):
        validate_target_directory(src, nested)


def test_custom_target_directory_execute_and_undo(tmp_path: Path) -> None:
    src = tmp_path / "inbox"
    dst = tmp_path / "archive"
    src.mkdir()
    dst.mkdir()
    pdf = src / "notes.pdf"
    pdf.write_bytes(b"pdf-content")

    db = HistoryDB(tmp_path / "hist.db")
    scan = scan_directory(src)
    plans = generate_rule_plan(scan, mode="type", target_root=dst)
    report = execute_plan(src, plans, db=db)

    assert report.success_count == 1
    assert not pdf.exists()
    assert (dst / "文档" / "notes.pdf").exists()

    undo_res = undo_batch(report.batch_id, db)
    assert undo_res["restored"] == 1
    assert pdf.exists()
    assert not (dst / "文档").exists()


def test_library_mode_reuses_existing_dirs_and_protects_missing_dir(tmp_path: Path) -> None:
    src = tmp_path / "downloads"
    lib = tmp_path / "library"
    src.mkdir()
    (lib / "课程资料").mkdir(parents=True)
    existing_pdf = lib / "课程资料" / "old.pdf"
    existing_pdf.write_bytes(b"existing-pdf-do-not-touch")

    new_pdf = src / "new_hw.pdf"
    new_mp3 = src / "lecture.mp3"
    new_pdf.write_bytes(b"new-hw")
    new_mp3.write_bytes(b"new-audio")

    scan = scan_directory(src)
    profile = scan_library(lib)
    plans = generate_library_plan(scan, profile)

    by_name = {p.source_path.name: p for p in plans}
    # 扩展名画像命中现有“课程资料”
    assert by_name["new_hw.pdf"].target_path == lib / "课程资料" / "new_hw.pdf"
    assert by_name["new_hw.pdf"].requires_new_dir is False
    assert by_name["new_hw.pdf"].selected is True

    # 图书馆没有音视频目录 -> 需请示，默认不勾选、不批准
    assert by_name["lecture.mp3"].requires_new_dir is True
    assert by_name["lecture.mp3"].user_approved is False
    assert by_name["lecture.mp3"].selected is False

    # 即使强行把 selected 设为 True 但未批准，executor 也必须安全拦截不建目录
    by_name["lecture.mp3"].selected = True
    db = HistoryDB(tmp_path / "lib.db")
    report = execute_plan(src, plans, db=db)

    assert report.success_count == 1
    assert report.skipped_count == 1
    assert (lib / "课程资料" / "new_hw.pdf").exists()
    assert existing_pdf.read_bytes() == b"existing-pdf-do-not-touch"
    assert new_mp3.exists()
    assert not (lib / "音视频").exists()
