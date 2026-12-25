"""SmartTidy 程序入口。"""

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
