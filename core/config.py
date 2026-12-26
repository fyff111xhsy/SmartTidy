"""环境变量配置与默认分类规则管理。

文件作用：
- 自动加载项目根目录 `.env` 文件，解析 `MOCK_MODE`、DeepSeek API 与本地数据目录配置。
- 定义默认文件扩展名分类表、扫描时跳过的系统/隐藏目录名，以及重复文件隔离目录名。
- 通过 `get_app_base_dir()` 兼容“源码直接运行”和“`PyInstaller` 打包为 `.exe`”两种路径场景。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DEFAULT_CATEGORIES: dict[str, tuple[str, ...]] = {
    "文档": (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".csv"),
    "图片": (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico"),
    "音视频": (".mp3", ".wav", ".flac", ".m4a", ".mp4", ".mkv", ".avi", ".mov"),
    "压缩包": (".zip", ".rar", ".7z", ".tar", ".gz"),
    "安装包": (".exe", ".msi", ".dmg", ".apk", ".iso"),
    "代码与数据": (".py", ".js", ".ts", ".java", ".c", ".cpp", ".json", ".yaml", ".yml", ".sql", ".xml"),
}

DEFAULT_EXCLUDED_DIRS: frozenset[str] = frozenset({
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "_重复文件待处理",
})

DUPLICATE_QUARANTINE_DIR = "_重复文件待处理"
OTHER_CATEGORY = "其他"


def get_app_base_dir() -> Path:
    """获取程序运行基准目录（兼容源码运行与 PyInstaller 打包）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


@dataclass(slots=True)
class AppConfig:
    """应用运行时配置。"""

    mock_mode: bool
    ai_api_key: str
    ai_base_url: str
    ai_model: str
    ai_timeout_seconds: float
    data_dir: Path

    @property
    def db_path(self) -> Path:
        return self.data_dir / "smarttidy.db"

    @property
    def settings_path(self) -> Path:
        return self.data_dir / "user_settings.json"

    @property
    def has_valid_ai_key(self) -> bool:
        key = self.ai_api_key.strip()
        return bool(key) and not key.startswith("your_")

    @classmethod
    def from_env(cls) -> AppConfig:
        mock_raw = os.getenv("MOCK_MODE", "true").strip().lower()
        mock_mode = mock_raw in {"1", "true", "yes", "on"}
        data_dir_raw = os.getenv("SMARTTIDY_DATA_DIR", "data").strip() or "data"
        data_dir = Path(data_dir_raw)
        if not data_dir.is_absolute():
            data_dir = get_app_base_dir() / data_dir
        data_dir.mkdir(parents=True, exist_ok=True)

        try:
            timeout = float(os.getenv("AI_TIMEOUT_SECONDS", "15"))
        except ValueError:
            timeout = 15.0

        return cls(
            mock_mode=mock_mode,
            ai_api_key=os.getenv("AI_API_KEY", "").strip(),
            ai_base_url=os.getenv("AI_BASE_URL", "https://api.deepseek.com").strip(),
            ai_model=os.getenv("AI_MODEL", "deepseek-chat").strip(),
            ai_timeout_seconds=timeout,
            data_dir=data_dir,
        )
