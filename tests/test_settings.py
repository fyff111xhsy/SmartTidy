"""v1.3 迭代测试：常规偏好设置、人群画像分类预设与自定义规则持久化。"""

from __future__ import annotations

from pathlib import Path

from core.rules import generate_rule_plan
from core.scanner import scan_directory
from core.settings import RULE_PROFILES, UserSettings, parse_extensions


def test_parse_extensions_normalizes_and_deduplicates() -> None:
    result = parse_extensions("pdf, .DOCX  md；pdf  .txt")
    assert result == [".pdf", ".docx", ".md", ".txt"]


def test_user_settings_save_and_load_roundtrip(tmp_path: Path) -> None:
    cfg_file = tmp_path / "user_settings.json"
    original = UserSettings(
        appearance_mode="Dark",
        default_organize_mode="hybrid",
        include_subdirs=False,
        detect_duplicates=False,
        auto_export_format="both",
        active_profile="custom",
        custom_categories={"发票凭证": [".pdf", ".ofd"]},
    )
    original.save(cfg_file)

    loaded = UserSettings.load(cfg_file)
    assert loaded.appearance_mode == "Dark"
    assert loaded.default_organize_mode == "hybrid"
    assert loaded.include_subdirs is False
    assert loaded.detect_duplicates is False
    assert loaded.auto_export_format == "both"
    assert loaded.active_profile == "custom"
    assert loaded.get_active_categories() == {"发票凭证": (".pdf", ".ofd")}


def test_corrupted_settings_json_falls_back_safely(tmp_path: Path) -> None:
    bad_file = tmp_path / "user_settings.json"
    bad_file.write_text("{not valid json", encoding="utf-8")

    loaded = UserSettings.load(bad_file)
    assert loaded.active_profile == "default"
    assert loaded.appearance_mode == "System"


def test_persona_profiles_and_custom_rules_drive_planner(tmp_path: Path) -> None:
    assert {"default", "developer", "office", "student", "designer", "custom"} <= set(RULE_PROFILES)

    work = tmp_path / "work"
    work.mkdir()
    (work / "design.psd").write_bytes(b"psd-bytes")
    (work / "invoice.ofd").write_bytes(b"ofd-bytes")

    scan = scan_directory(work)

    # 设计师画像会把 .psd 归入“设计工程源文件”
    designer_settings = UserSettings(active_profile="designer")
    designer_plans = generate_rule_plan(scan, categories=designer_settings.get_active_categories())
    by_name = {p.source_path.name: p.category for p in designer_plans}
    assert by_name["design.psd"] == "设计工程源文件"

    # 自定义规则会把 .ofd 归入“电子发票”
    custom_settings = UserSettings(
        active_profile="custom",
        custom_categories={"电子发票": [".ofd", ".pdf"]},
    )
    custom_plans = generate_rule_plan(scan, categories=custom_settings.get_active_categories())
    custom_by_name = {p.source_path.name: p.category for p in custom_plans}
    assert custom_by_name["invoice.ofd"] == "电子发票"
