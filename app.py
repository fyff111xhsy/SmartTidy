"""SmartTidy 桌面应用唯一入口。

文件作用：
- 读取环境变量与运行配置（`AppConfig.from_env()`）。
- 初始化本地 SQLite 历史数据库（`HistoryDB`）。
- 装配依赖并启动 `CustomTkinter` 主窗口事件循环。
"""

from __future__ import annotations

from core.config import AppConfig
from core.db import HistoryDB
from ui.main_window import MainWindow


def main() -> None:
    config = AppConfig.from_env()
    db = HistoryDB(config.db_path)
    app = MainWindow(config=config, db=db)
    app.mainloop()


if __name__ == "__main__":
    main()
