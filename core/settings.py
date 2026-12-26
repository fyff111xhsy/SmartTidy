"""用户偏好设置、人群画像分类预设与自定义规则持久化模块。

文件作用：
- 基于常见办公与学习人群习惯，内置 5 套离线分类规则画像：
  `default`（通用默认）、`developer`（程序员）、`office`（普通白领）、
  `student`（学生科研）、`designer`（设计师/自媒体），并支持 `custom`（完全自定义）。
- 使用 `UserSettings` 将常规软件设置项与自定义分类规则保存到本地 JSON
  （默认 `data/user_settings.json`，已被 `.gitignore` 忽略）。
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from core.config import DEFAULT_CATEGORIES

AppearanceMode = Literal["System", "Light", "Dark"]
OrganizeMode = Literal["type", "month", "hybrid"]
ExportFormat = Literal["markdown", "csv", "both", "none"]
ProfileKey = Literal["default", "developer", "office", "student", "designer", "custom"]

# 预设人群画像分类规则（参考业界常见目录管理规范与典型文件后缀分布）
RULE_PROFILES: dict[str, dict[str, object]] = {
    "default": {
        "label": "通用默认",
        "description": "结构简洁，覆盖日常文档、图片、音视频、压缩包、安装包与代码。",
        "categories": {k: list(v) for k, v in DEFAULT_CATEGORIES.items()},
    },
    "developer": {
        "label": "程序员 / 开发者",
        "description": "细化源码、配置数据、技术文档、数据库日志、镜像安装包等工程类型。",
        "categories": {
            "源码与脚本": [".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".cpp", ".h", ".go", ".rs", ".sh", ".ps1", ".bat"],
            "配置与数据": [".json", ".yaml", ".yml", ".toml", ".ini", ".xml", ".env", ".csv"],
            "前端与标记": [".html", ".css", ".scss", ".vue", ".svelte", ".svg"],
            "技术文档与笔记": [".md", ".txt", ".pdf", ".doc", ".docx", ".rst", ".tex"],
            "数据库与日志": [".db", ".sqlite", ".sql", ".log"],
            "压缩归档": [".zip", ".tar", ".gz", ".7z", ".rar", ".bz2"],
            "安装与镜像": [".exe", ".msi", ".dmg", ".iso", ".whl", ".apk"],
            "图片与截图": [".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"],
            "音视频": [".mp4", ".mov", ".mkv", ".mp3", ".wav"],
        },
    },
    "office": {
        "label": "普通白领 / 办公族",
        "description": "少而精的大类划分，突出文档、表格财务、PPT 汇报与邮件归档。",
        "categories": {
            "文档与报告": [".pdf", ".doc", ".docx", ".txt", ".rtf", ".md"],
            "表格与财务": [".xls", ".xlsx", ".csv", ".ods"],
            "演示汇报": [".ppt", ".pptx", ".key", ".odp"],
            "图片与扫描件": [".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"],
            "邮件与归档": [".eml", ".msg", ".zip", ".rar", ".7z"],
            "音视频会议": [".mp3", ".m4a", ".wav", ".mp4", ".avi", ".mov"],
            "软件工具": [".exe", ".msi", ".dmg"],
        },
    },
    "student": {
        "label": "学生 / 科研党",
        "description": "突出文献/电子书、课程作业、课件、实验数据与代码笔记本。",
        "categories": {
            "文献与电子书": [".pdf", ".epub", ".mobi", ".azw3", ".caj", ".tex", ".bib"],
            "作业与笔记": [".doc", ".docx", ".md", ".txt", ".rtf", ".xmind"],
            "课程演示PPT": [".ppt", ".pptx", ".key", ".odp"],
            "实验数据表格": [".xlsx", ".xls", ".csv", ".sav", ".mat"],
            "代码与笔记本": [".py", ".ipynb", ".r", ".java", ".c", ".cpp", ".m", ".json"],
            "图片与图表": [".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif"],
            "网课音视频": [".mp4", ".mkv", ".avi", ".mp3", ".m4a", ".wav"],
            "压缩资料包": [".zip", ".rar", ".7z", ".tar", ".gz"],
            "学习软件": [".exe", ".msi", ".dmg", ".apk"],
        },
    },
    "designer": {
        "label": "设计师 / 自媒体",
        "description": "区分工程源文件、成品导出图、矢量字体、剪辑工程与音频配乐。",
        "categories": {
            "设计工程源文件": [".psd", ".psb", ".ai", ".fig", ".sketch", ".xd", ".blend", ".c4d", ".prproj", ".aep", ".kra"],
            "成品导出图片": [".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff"],
            "矢量与图标": [".svg", ".eps", ".ico", ".icns"],
            "字体素材": [".ttf", ".otf", ".woff", ".woff2"],
            "视频素材": [".mp4", ".mov", ".mkv", ".avi", ".flv", ".webm"],
            "音频与配乐": [".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg"],
            "需求与交付文档": [".pdf", ".doc", ".docx", ".ppt", ".pptx", ".txt", ".md"],
            "压缩素材包": [".zip", ".rar", ".7z"],
        },
    },
    "custom": {
        "label": "自定义规则",
        "description": "由你自由增删分类名称与文件后缀，立即生效并自动保存到本地。",
        "categories": {},
    },
}


def parse_extensions(raw_text: str) -> list[str]:
    """将用户输入的扩展名字符串规范化为去重后的小写列表（自动补全前导点号）。"""
    tokens = [t.strip().lower() for t in re.split(r"[,，;；\s]+", raw_text) if t.strip()]
    normalized: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        ext = token if token.startswith(".") else f".{token}"
        if len(ext) < 2 or ext in seen:
            continue
        seen.add(ext)
        normalized.append(ext)
    return normalized


def clone_profile_categories(profile_key: str) -> dict[str, list[str]]:
    """复制某个预设画像的分类规则，避免直接修改全局常量。"""
    profile = RULE_PROFILES.get(profile_key) or RULE_PROFILES["default"]
    cats = profile["categories"]
    assert isinstance(cats, dict)
    return {name: list(exts) for name, exts in cats.items()}


@dataclass(slots=True)
class UserSettings:
    """应用常规偏好设置与分类规则配置（持久化到 data/user_settings.json）。"""

    appearance_mode: AppearanceMode = "System"
    default_organize_mode: OrganizeMode = "type"
    include_subdirs: bool = True
    detect_duplicates: bool = True
    auto_export_format: ExportFormat = "markdown"
    active_profile: ProfileKey = "default"
    custom_categories: dict[str, list[str]] = field(
        default_factory=lambda: clone_profile_categories("default")
    )

    def get_active_categories(self) -> dict[str, tuple[str, ...]]:
        """返回当前生效的 `{分类名: (扩展名元组...)}` 规则表。"""
        if self.active_profile == "custom":
            source = self.custom_categories or clone_profile_categories("default")
        else:
            source = clone_profile_categories(self.active_profile)
        return {name: tuple(exts) for name, exts in source.items() if exts}

    def save(self, settings_path: Path) -> Path:
        """将设置保存为 UTF-8 JSON 文件。"""
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return settings_path

    @classmethod
    def load(cls, settings_path: Path) -> UserSettings:
        """从 JSON 文件加载设置；文件不存在或损坏时安全回退到默认值。"""
        if not settings_path.exists():
            return cls()
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(data, dict):
            return cls()

        appearance = data.get("appearance_mode", "System")
        if appearance not in ("System", "Light", "Dark"):
            appearance = "System"

        org_mode = data.get("default_organize_mode", "type")
        if org_mode not in ("type", "month", "hybrid"):
            org_mode = "type"

        export_fmt = data.get("auto_export_format", "markdown")
        if export_fmt not in ("markdown", "csv", "both", "none"):
            export_fmt = "markdown"

        profile = data.get("active_profile", "default")
        if profile not in RULE_PROFILES:
            profile = "default"

        raw_custom = data.get("custom_categories")
        custom_cats: dict[str, list[str]] = {}
        if isinstance(raw_custom, dict):
            for name, exts in raw_custom.items():
                if isinstance(name, str) and name.strip() and isinstance(exts, list):
                    parsed = parse_extensions(" ".join(str(x) for x in exts))
                    if parsed:
                        custom_cats[name.strip()] = parsed
        if not custom_cats:
            custom_cats = clone_profile_categories("default")

        return cls(
            appearance_mode=appearance,
            default_organize_mode=org_mode,
            include_subdirs=bool(data.get("include_subdirs", True)),
            detect_duplicates=bool(data.get("detect_duplicates", True)),
            auto_export_format=export_fmt,
            active_profile=profile,
            custom_categories=custom_cats,
        )
