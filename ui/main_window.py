"""SmartTidy 桌面主窗口（现代 Agent 工作台风格）。

文件作用：
- 构建应用主框架：左侧导航栏 + 右侧四张核心视图（扫描体检、预览执行、历史撤销、规则设置）。
- 仅负责界面展示、用户输入校验与线程调度，所有文件系统/数据库/AI 逻辑均调用 `core/`。

线程安全约定：
- 扫描、执行等耗时操作均在 `threading.Thread(..., daemon=True)` 中运行，
  通过 `self.after(0, ...)` 回到 Tkinter 主线程更新界面，避免窗口“未响应”。
"""

from __future__ import annotations

import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.ai_planner import enhance_plan_with_ai
from core.config import AppConfig
from core.db import HistoryDB
from core.executor import execute_plan, undo_batch
from core.library import generate_library_plan, scan_library
from core.models import ExecutionReport, PlanItem, ScanResult
from core.reporter import export_csv_report, export_markdown_report
from core.rules import generate_rule_plan, validate_target_directory
from core.scanner import scan_directory
from core.settings import (
    RULE_PROFILES,
    UserSettings,
    clone_profile_categories,
    parse_extensions,
)
from ui import theme


def _format_size(num_bytes: int) -> str:
    """将字节数格式化为易读的单位字符串。"""
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{num_bytes} B"


def _make_badge(
    parent: ctk.CTkBaseClass,
    text: str,
    bg: tuple[str, str],
    fg: tuple[str, str],
) -> ctk.CTkLabel:
    """创建现代圆角状态徽章（Pill Badge）。"""
    return ctk.CTkLabel(
        parent,
        text=f" {text} ",
        fg_color=bg,
        text_color=fg,
        corner_radius=theme.RADIUS_BADGE,
        font=ctk.CTkFont(size=11, weight="bold"),
        height=22,
    )


class MainWindow(ctk.CTk):
    """SmartTidy 主应用窗口。"""

    def __init__(self, config: AppConfig, db: HistoryDB) -> None:
        super().__init__()
        self.config = config
        self.db = db
        self.user_settings = UserSettings.load(config.settings_path)

        # 窗口基础参数
        self.title("SmartTidy · 智能文件整理助手")
        self.geometry("1100x720")
        self.minsize(900, 580)
        ctk.set_appearance_mode(self.user_settings.appearance_mode)
        ctk.set_default_color_theme("blue")
        self.configure(fg_color=theme.COLOR_BG)

        # 会话状态
        self.selected_dir: Path | None = None
        self.target_dir: Path | None = None
        self.last_scan: ScanResult | None = None
        self.current_plans: list[PlanItem] = []
        self.last_report: ExecutionReport | None = None
        self.preview_filter: str = "all"
        self.preview_limit: int = theme.PREVIEW_PAGE_SIZE
        self._last_notice: str = ""
        self._active_page: str = "scan"

        self._build_layout()
        self._show_page("scan")

    # =========================================================================
    # 整体骨架：左侧导航栏 + 右侧内容区
    # =========================================================================
    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        sidebar = ctk.CTkFrame(
            self,
            width=210,
            corner_radius=0,
            fg_color=theme.COLOR_SIDEBAR,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(8, weight=1)

        # 品牌标识区
        brand_box = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand_box.grid(row=0, column=0, padx=18, pady=(24, 18), sticky="ew")
        ctk.CTkLabel(
            brand_box,
            text="SmartTidy",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=theme.COLOR_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            brand_box,
            text="本地优先 · 可回滚整理工作台",
            font=ctk.CTkFont(size=11),
            text_color=theme.COLOR_TEXT_SECONDARY,
        ).pack(anchor="w", pady=(2, 0))

        # 导航菜单
        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("scan", "①  扫描与体检"),
            ("preview", "②  预览与执行"),
            ("history", "③  历史与撤销"),
            ("settings", "④  规则与设置"),
        ]
        for idx, (key, text) in enumerate(nav_items, start=2):
            btn = ctk.CTkButton(
                sidebar,
                text=text,
                anchor="w",
                height=38,
                corner_radius=theme.RADIUS_BTN,
                font=ctk.CTkFont(size=13, weight="bold"),
                fg_color="transparent",
                hover_color=theme.NAV_HOVER_BG,
                text_color=theme.NAV_IDLE_FG,
                command=lambda k=key: self._show_page(k),
            )
            btn.grid(row=idx, column=0, padx=12, pady=3, sticky="ew")
            self.nav_buttons[key] = btn

        # 底部状态与主题切换
        footer = ctk.CTkFrame(sidebar, fg_color="transparent")
        footer.grid(row=9, column=0, padx=14, pady=16, sticky="ew")

        if self.config.mock_mode:
            mode_badge = _make_badge(footer, "离线 Mock", theme.BADGE_NEUTRAL_BG, theme.BADGE_NEUTRAL_FG)
        else:
            mode_badge = _make_badge(footer, f"AI · {self.config.ai_model}", theme.BADGE_AI_BG, theme.BADGE_AI_FG)
        mode_badge.pack(anchor="w", pady=(0, 10))

        self.theme_switch = ctk.CTkSwitch(
            footer,
            text="深色模式",
            font=ctk.CTkFont(size=12),
            text_color=theme.COLOR_TEXT_SECONDARY,
            progress_color=theme.COLOR_PRIMARY,
            command=self._toggle_appearance,
        )
        if self.user_settings.appearance_mode == "Dark":
            self.theme_switch.select()
        self.theme_switch.pack(anchor="w")

        # 右侧主内容容器
        self.content = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=28, pady=24)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        self.pages: dict[str, ctk.CTkFrame] = {
            "scan": self._build_scan_page(),
            "preview": self._build_preview_page(),
            "history": self._build_history_page(),
            "settings": self._build_settings_page(),
        }

    def _toggle_appearance(self) -> None:
        mode = "Dark" if self.theme_switch.get() else "Light"
        self.user_settings.appearance_mode = mode  # type: ignore[assignment]
        ctk.set_appearance_mode(mode)
        self.user_settings.save(self.config.settings_path)
        if hasattr(self, "pref_appearance_var"):
            self.pref_appearance_var.set(mode)

    def _show_page(self, key: str) -> None:
        """切换当前视图并同步侧边栏选中高亮。"""
        self._active_page = key
        for name, btn in self.nav_buttons.items():
            if name == key:
                btn.configure(fg_color=theme.NAV_ACTIVE_BG, text_color=theme.NAV_ACTIVE_FG)
            else:
                btn.configure(fg_color="transparent", text_color=theme.NAV_IDLE_FG)

        for frame in self.pages.values():
            frame.grid_forget()
        self.pages[key].grid(row=0, column=0, sticky="nsew")

        if key == "history":
            self._refresh_history()

    # =========================================================================
    # 页面 1：扫描与体检
    # =========================================================================
    def _build_scan_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        # 标题栏
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        ctk.CTkLabel(
            header,
            text="扫描与目录体检",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=theme.COLOR_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text="先只读分析文件夹组成与重复文件，不会修改任何数据。",
            font=ctk.CTkFont(size=13),
            text_color=theme.COLOR_TEXT_SECONDARY,
        ).pack(anchor="w", pady=(2, 0))

        # 路径选择卡片
        picker_card = ctk.CTkFrame(
            page,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        picker_card.grid(row=1, column=0, sticky="ew", pady=(0, 16))
        picker_card.grid_columnconfigure(0, weight=1)

        self.dir_entry = ctk.CTkEntry(
            picker_card,
            height=38,
            corner_radius=theme.RADIUS_BTN,
            border_color=theme.COLOR_BORDER,
            placeholder_text="选择需要整理的文件夹（建议先用 demo_workspace 体验）...",
        )
        self.dir_entry.grid(row=0, column=0, padx=(14, 8), pady=14, sticky="ew")

        ctk.CTkButton(
            picker_card,
            text="浏览目录",
            width=96,
            height=38,
            corner_radius=theme.RADIUS_BTN,
            fg_color=theme.COLOR_SURFACE_MUTED,
            hover_color=theme.COLOR_BORDER,
            text_color=theme.COLOR_TEXT,
            command=self._choose_dir,
        ).grid(row=0, column=1, padx=(0, 8), pady=14)

        self.scan_btn = ctk.CTkButton(
            picker_card,
            text="开始扫描",
            width=112,
            height=38,
            corner_radius=theme.RADIUS_BTN,
            fg_color=theme.COLOR_PRIMARY,
            hover_color=theme.COLOR_PRIMARY_HOVER,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._start_scan,
        )
        self.scan_btn.grid(row=0, column=2, padx=(0, 14), pady=14)

        # 4 张 KPI 指标卡片
        kpi_row = ctk.CTkFrame(page, fg_color="transparent")
        kpi_row.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        self.kpi_labels: dict[str, ctk.CTkLabel] = {}
        kpis = [
            ("files", "文件总数", "—"),
            ("size", "总占用空间", "—"),
            ("dup_groups", "重复文件组", "—"),
            ("reclaim", "可隔离冗余", "—"),
        ]
        for col, (key, title, initial) in enumerate(kpis):
            kpi_row.grid_columnconfigure(col, weight=1)
            card = ctk.CTkFrame(
                kpi_row,
                fg_color=theme.COLOR_SURFACE,
                corner_radius=theme.RADIUS_CARD,
                border_width=1,
                border_color=theme.COLOR_BORDER,
            )
            padx = (0, 8) if col < 3 else (0, 0)
            card.grid(row=0, column=col, sticky="ew", padx=padx)
            ctk.CTkLabel(
                card,
                text=title,
                font=ctk.CTkFont(size=12),
                text_color=theme.COLOR_TEXT_SECONDARY,
            ).pack(anchor="w", padx=16, pady=(14, 2))
            val_label = ctk.CTkLabel(
                card,
                text=initial,
                font=ctk.CTkFont(size=22, weight="bold"),
                text_color=theme.COLOR_TEXT,
            )
            val_label.pack(anchor="w", padx=16, pady=(0, 14))
            self.kpi_labels[key] = val_label

        # 扫描详情卡片（扩展名条形分布 + 下一步引导）
        self.scan_detail_card = ctk.CTkFrame(
            page,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        self.scan_detail_card.grid(row=3, column=0, sticky="nsew")
        self.scan_detail_card.grid_columnconfigure(0, weight=1)
        self.scan_detail_card.grid_rowconfigure(1, weight=1)

        detail_head = ctk.CTkFrame(self.scan_detail_card, fg_color="transparent")
        detail_head.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 6))
        ctk.CTkLabel(
            detail_head,
            text="类型分布与诊断",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=theme.COLOR_TEXT,
        ).pack(side="left")

        self.goto_preview_btn = ctk.CTkButton(
            detail_head,
            text="去生成整理方案 →",
            height=30,
            corner_radius=theme.RADIUS_BTN,
            fg_color=theme.NAV_ACTIVE_BG,
            hover_color=theme.COLOR_BORDER,
            text_color=theme.NAV_ACTIVE_FG,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=lambda: self._show_page("preview"),
        )
        self.goto_preview_btn.pack(side="right")

        self.scan_scroll = ctk.CTkScrollableFrame(self.scan_detail_card, fg_color="transparent")
        self.scan_scroll.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.scan_scroll.grid_columnconfigure(1, weight=1)
        self._render_scan_empty("尚未扫描目录。点击上方「浏览目录」选择一个测试文件夹开始分析。")
        return page

    def _render_scan_empty(self, message: str) -> None:
        for w in self.scan_scroll.winfo_children():
            w.destroy()
        ctk.CTkLabel(
            self.scan_scroll,
            text=message,
            font=ctk.CTkFont(size=13),
            text_color=theme.COLOR_TEXT_SECONDARY,
        ).grid(row=0, column=0, columnspan=3, padx=12, pady=36)

    # =========================================================================
    # 页面 2：预览与执行（现代可筛选/可勾选卡片列表）
    # =========================================================================
    def _build_preview_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(5, weight=1)

        # 标题栏
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ctk.CTkLabel(
            header,
            text="预览方案与安全执行",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=theme.COLOR_TEXT,
        ).pack(anchor="w")

        # 策略配置卡片
        cfg_card = ctk.CTkFrame(
            page,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        cfg_card.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        cfg_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            cfg_card, text="存放位置", font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.COLOR_TEXT_SECONDARY
        ).grid(row=0, column=0, padx=(14, 8), pady=(12, 6), sticky="w")
        self.target_dir_entry = ctk.CTkEntry(
            cfg_card,
            height=34,
            corner_radius=theme.RADIUS_BTN,
            border_color=theme.COLOR_BORDER,
            placeholder_text="留空则原地整理；也可指定外部目录或现有“图书馆”目录...",
        )
        self.target_dir_entry.grid(row=0, column=1, padx=4, pady=(12, 6), sticky="ew")
        ctk.CTkButton(
            cfg_card,
            text="选择目标",
            width=84,
            height=34,
            corner_radius=theme.RADIUS_BTN,
            fg_color=theme.COLOR_SURFACE_MUTED,
            hover_color=theme.COLOR_BORDER,
            text_color=theme.COLOR_TEXT,
            command=self._choose_target_dir,
        ).grid(row=0, column=2, padx=(6, 4), pady=(12, 6))
        ctk.CTkButton(
            cfg_card,
            text="清空",
            width=54,
            height=34,
            corner_radius=theme.RADIUS_BTN,
            fg_color="transparent",
            hover_color=theme.COLOR_SURFACE_MUTED,
            text_color=theme.COLOR_TEXT_SECONDARY,
            command=self._clear_target_dir,
        ).grid(row=0, column=3, padx=(0, 12), pady=(12, 6))

        # 选项与主操作栏
        opt_row = ctk.CTkFrame(cfg_card, fg_color="transparent")
        opt_row.grid(row=1, column=0, columnspan=4, sticky="ew", padx=14, pady=(4, 12))

        self.mode_var = ctk.StringVar(value=self.user_settings.default_organize_mode)
        ctk.CTkOptionMenu(
            opt_row,
            variable=self.mode_var,
            values=["type", "month", "hybrid"],
            width=102,
            height=32,
            corner_radius=theme.RADIUS_BTN,
        ).pack(side="left", padx=(0, 12))

        self.library_mode_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            opt_row,
            text="图书馆模式（不改动已有文件）",
            variable=self.library_mode_var,
            font=ctk.CTkFont(size=12),
            checkbox_width=18,
            checkbox_height=18,
        ).pack(side="left", padx=(0, 14))

        self.use_ai_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            opt_row,
            text="AI 优化（自动降级）",
            variable=self.use_ai_var,
            font=ctk.CTkFont(size=12),
            checkbox_width=18,
            checkbox_height=18,
        ).pack(side="left", padx=(0, 14))

        self.exec_btn = ctk.CTkButton(
            opt_row,
            text="安全执行整理",
            width=120,
            height=34,
            corner_radius=theme.RADIUS_BTN,
            fg_color=theme.COLOR_PRIMARY,
            hover_color=theme.COLOR_PRIMARY_HOVER,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._execute_current_plan,
        )
        self.exec_btn.pack(side="right")

        ctk.CTkButton(
            opt_row,
            text="生成预览方案",
            width=112,
            height=34,
            corner_radius=theme.RADIUS_BTN,
            fg_color=theme.NAV_ACTIVE_BG,
            hover_color=theme.COLOR_BORDER,
            text_color=theme.NAV_ACTIVE_FG,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._generate_plan,
        ).pack(side="right", padx=(0, 8))

        # 状态提示条（Agent 执行回执）
        self.notice_bar = ctk.CTkLabel(
            page,
            text="提示：生成方案后可按状态筛选、搜索文件名，并逐条勾选控制是否执行。",
            anchor="w",
            fg_color=theme.COLOR_SURFACE_MUTED,
            text_color=theme.COLOR_TEXT_SECONDARY,
            corner_radius=theme.RADIUS_BTN,
            font=ctk.CTkFont(size=12),
            height=32,
            padx=12,
        )
        self.notice_bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))

        # 图书馆模式“请示新建目录”审批栏（仅在存在待请示项时显示）
        self.approval_bar = ctk.CTkFrame(
            page,
            fg_color=theme.BADGE_WARN_BG,
            corner_radius=theme.RADIUS_BTN,
            border_width=1,
            border_color=theme.BADGE_WARN_FG,
        )
        self.approval_label = ctk.CTkLabel(
            self.approval_bar,
            text="",
            anchor="w",
            text_color=theme.BADGE_WARN_FG,
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.approval_label.pack(side="left", padx=12, pady=8)
        ctk.CTkButton(
            self.approval_bar,
            text="跳过待请示项",
            width=102,
            height=28,
            corner_radius=theme.RADIUS_BADGE,
            fg_color="transparent",
            hover_color=theme.COLOR_BORDER,
            text_color=theme.BADGE_WARN_FG,
            border_width=1,
            border_color=theme.BADGE_WARN_FG,
            command=lambda: self._set_new_dir_approval(False),
        ).pack(side="right", padx=(4, 12), pady=6)
        ctk.CTkButton(
            self.approval_bar,
            text="批准新建缺失目录",
            width=128,
            height=28,
            corner_radius=theme.RADIUS_BADGE,
            fg_color=theme.BADGE_WARN_FG,
            hover_color="#92400E",
            text_color="#FFFFFF",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=lambda: self._set_new_dir_approval(True),
        ).pack(side="right", padx=4, pady=6)

        # 搜索 + 状态筛选工具栏（解决文件很多时看不清的问题）
        filter_bar = ctk.CTkFrame(page, fg_color="transparent")
        filter_bar.grid(row=4, column=0, sticky="ew", pady=(0, 8))
        filter_bar.grid_columnconfigure(5, weight=1)

        self.filter_buttons: dict[str, ctk.CTkButton] = {}
        filters = [
            ("all", "全部"),
            ("move", "常规归档"),
            ("approval", "需请示"),
            ("dup", "重复隔离"),
        ]
        for col, (fkey, label) in enumerate(filters):
            btn = ctk.CTkButton(
                filter_bar,
                text=label,
                width=74,
                height=30,
                corner_radius=theme.RADIUS_BADGE,
                font=ctk.CTkFont(size=12, weight="bold"),
                fg_color=theme.NAV_ACTIVE_BG if fkey == "all" else theme.COLOR_SURFACE,
                hover_color=theme.COLOR_SURFACE_MUTED,
                text_color=theme.NAV_ACTIVE_FG if fkey == "all" else theme.COLOR_TEXT_SECONDARY,
                border_width=1,
                border_color=theme.COLOR_BORDER,
                command=lambda k=fkey: self._set_preview_filter(k),
            )
            btn.grid(row=0, column=col, padx=(0, 6))
            self.filter_buttons[fkey] = btn

        self.search_var = ctk.StringVar(value="")
        search_entry = ctk.CTkEntry(
            filter_bar,
            textvariable=self.search_var,
            height=30,
            corner_radius=theme.RADIUS_BADGE,
            border_color=theme.COLOR_BORDER,
            placeholder_text="搜索文件名或分类...",
        )
        search_entry.grid(row=0, column=5, padx=(8, 6), sticky="ew")
        search_entry.bind("<KeyRelease>", lambda _e: self._reset_limit_and_render())

        ctk.CTkButton(
            filter_bar,
            text="全选",
            width=52,
            height=30,
            corner_radius=theme.RADIUS_BADGE,
            fg_color="transparent",
            hover_color=theme.COLOR_SURFACE_MUTED,
            text_color=theme.COLOR_TEXT_SECONDARY,
            command=lambda: self._toggle_filtered_selection(True),
        ).grid(row=0, column=6, padx=(0, 2))
        ctk.CTkButton(
            filter_bar,
            text="全不选",
            width=56,
            height=30,
            corner_radius=theme.RADIUS_BADGE,
            fg_color="transparent",
            hover_color=theme.COLOR_SURFACE_MUTED,
            text_color=theme.COLOR_TEXT_SECONDARY,
            command=lambda: self._toggle_filtered_selection(False),
        ).grid(row=0, column=7)

        # 可滚动卡片列表容器
        list_shell = ctk.CTkFrame(
            page,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        list_shell.grid(row=5, column=0, sticky="nsew")
        list_shell.grid_columnconfigure(0, weight=1)
        list_shell.grid_rowconfigure(0, weight=1)

        self.preview_scroll = ctk.CTkScrollableFrame(list_shell, fg_color="transparent")
        self.preview_scroll.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        self.preview_scroll.grid_columnconfigure(0, weight=1)
        self._render_preview_empty("尚未生成整理方案。请先完成扫描，再点击「生成预览方案」。")
        return page

    def _render_preview_empty(self, message: str) -> None:
        for w in self.preview_scroll.winfo_children():
            w.destroy()
        ctk.CTkLabel(
            self.preview_scroll,
            text=message,
            font=ctk.CTkFont(size=13),
            text_color=theme.COLOR_TEXT_SECONDARY,
        ).grid(row=0, column=0, padx=16, pady=48)

    # =========================================================================
    # 页面 3：历史与撤销
    # =========================================================================
    def _build_history_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(page, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        ctk.CTkLabel(
            header,
            text="历史批次与一键撤销",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=theme.COLOR_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text="每一次整理都会记录完整路径日志，随时按逆序无损还原。",
            font=ctk.CTkFont(size=13),
            text_color=theme.COLOR_TEXT_SECONDARY,
        ).pack(anchor="w", pady=(2, 0))

        self.history_scroll = ctk.CTkScrollableFrame(
            page,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        self.history_scroll.grid(row=1, column=0, sticky="nsew")
        self.history_scroll.grid_columnconfigure(0, weight=1)
        return page

    # =========================================================================
    # 页面 4：规则与设置（常规偏好 + 人群画像预设 + 自定义规则编辑器）
    # =========================================================================
    def _build_settings_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(page, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ctk.CTkLabel(
            header,
            text="规则与偏好设置",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=theme.COLOR_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text="配置常规软件偏好、选择适合你的人群分类画像，或自由编写专属分类规则。",
            font=ctk.CTkFont(size=13),
            text_color=theme.COLOR_TEXT_SECONDARY,
        ).pack(anchor="w", pady=(2, 0))

        scroll = ctk.CTkScrollableFrame(page, fg_color="transparent")
        scroll.grid(row=1, column=0, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)

        # ---- 卡片 1：常规软件设置 ----
        pref_card = ctk.CTkFrame(
            scroll,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        pref_card.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        pref_card.grid_columnconfigure(1, weight=1)
        pref_card.grid_columnconfigure(3, weight=1)

        ctk.CTkLabel(
            pref_card, text="常规设置", font=ctk.CTkFont(size=14, weight="bold"), text_color=theme.COLOR_TEXT
        ).grid(row=0, column=0, columnspan=4, padx=16, pady=(14, 10), sticky="w")

        self.pref_appearance_var = ctk.StringVar(value=self.user_settings.appearance_mode)
        self.pref_mode_var = ctk.StringVar(value=self.user_settings.default_organize_mode)
        self.pref_subdirs_var = ctk.BooleanVar(value=self.user_settings.include_subdirs)
        self.pref_dup_var = ctk.BooleanVar(value=self.user_settings.detect_duplicates)
        self.pref_export_var = ctk.StringVar(value=self.user_settings.auto_export_format)

        ctk.CTkLabel(pref_card, text="界面主题", font=ctk.CTkFont(size=12), text_color=theme.COLOR_TEXT_SECONDARY).grid(
            row=1, column=0, padx=(16, 8), pady=6, sticky="w"
        )
        ctk.CTkOptionMenu(
            pref_card, variable=self.pref_appearance_var, values=["System", "Light", "Dark"], width=120, height=30
        ).grid(row=1, column=1, padx=4, pady=6, sticky="w")

        ctk.CTkLabel(pref_card, text="默认归档方式", font=ctk.CTkFont(size=12), text_color=theme.COLOR_TEXT_SECONDARY).grid(
            row=1, column=2, padx=(16, 8), pady=6, sticky="w"
        )
        ctk.CTkOptionMenu(
            pref_card, variable=self.pref_mode_var, values=["type", "month", "hybrid"], width=120, height=30
        ).grid(row=1, column=3, padx=(4, 16), pady=6, sticky="w")

        ctk.CTkLabel(pref_card, text="报告自动导出", font=ctk.CTkFont(size=12), text_color=theme.COLOR_TEXT_SECONDARY).grid(
            row=2, column=0, padx=(16, 8), pady=6, sticky="w"
        )
        ctk.CTkOptionMenu(
            pref_card,
            variable=self.pref_export_var,
            values=["markdown", "csv", "both", "none"],
            width=120,
            height=30,
        ).grid(row=2, column=1, padx=4, pady=6, sticky="w")

        ctk.CTkCheckBox(
            pref_card, text="扫描包含子文件夹", variable=self.pref_subdirs_var, font=ctk.CTkFont(size=12)
        ).grid(row=2, column=2, padx=(16, 8), pady=6, sticky="w")
        ctk.CTkCheckBox(
            pref_card, text="自动检测重复文件", variable=self.pref_dup_var, font=ctk.CTkFont(size=12)
        ).grid(row=2, column=3, padx=(4, 16), pady=6, sticky="w")

        btn_row = ctk.CTkFrame(pref_card, fg_color="transparent")
        btn_row.grid(row=3, column=0, columnspan=4, sticky="ew", padx=16, pady=(8, 14))
        ctk.CTkButton(
            btn_row,
            text="保存常规设置",
            width=116,
            height=32,
            corner_radius=theme.RADIUS_BTN,
            fg_color=theme.COLOR_PRIMARY,
            hover_color=theme.COLOR_PRIMARY_HOVER,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._save_general_settings,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            btn_row,
            text="恢复默认设置",
            width=108,
            height=32,
            corner_radius=theme.RADIUS_BTN,
            fg_color=theme.COLOR_SURFACE_MUTED,
            hover_color=theme.COLOR_BORDER,
            text_color=theme.COLOR_TEXT,
            command=self._reset_all_settings,
        ).pack(side="left")

        # ---- 卡片 2：人群画像分类预设 ----
        profile_card = ctk.CTkFrame(
            scroll,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        profile_card.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        profile_card.grid_columnconfigure(0, weight=1)

        p_head = ctk.CTkFrame(profile_card, fg_color="transparent")
        p_head.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        ctk.CTkLabel(
            p_head, text="人群画像分类预设", font=ctk.CTkFont(size=14, weight="bold"), text_color=theme.COLOR_TEXT
        ).pack(side="left")
        ctk.CTkButton(
            p_head,
            text="复制当前预设到自定义区 →",
            height=28,
            corner_radius=theme.RADIUS_BADGE,
            fg_color=theme.NAV_ACTIVE_BG,
            hover_color=theme.COLOR_BORDER,
            text_color=theme.NAV_ACTIVE_FG,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._copy_profile_to_custom,
        ).pack(side="right")

        profile_grid = ctk.CTkFrame(profile_card, fg_color="transparent")
        profile_grid.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 6))
        self.profile_buttons: dict[str, ctk.CTkButton] = {}
        for idx, (pkey, pdata) in enumerate(RULE_PROFILES.items()):
            r, c = divmod(idx, 3)
            profile_grid.grid_columnconfigure(c, weight=1)
            btn = ctk.CTkButton(
                profile_grid,
                text=str(pdata["label"]),
                height=34,
                corner_radius=theme.RADIUS_BTN,
                font=ctk.CTkFont(size=12, weight="bold"),
                border_width=1,
                border_color=theme.COLOR_BORDER,
                command=lambda k=pkey: self._select_rule_profile(k),
            )
            btn.grid(row=r, column=c, padx=4, pady=4, sticky="ew")
            self.profile_buttons[pkey] = btn

        self.profile_desc_label = ctk.CTkLabel(
            profile_card,
            text="",
            anchor="w",
            font=ctk.CTkFont(size=12),
            text_color=theme.COLOR_TEXT_SECONDARY,
        )
        self.profile_desc_label.grid(row=2, column=0, padx=18, pady=(2, 12), sticky="w")

        # ---- 卡片 3：当前生效规则 & 自定义规则编辑器 ----
        rules_card = ctk.CTkFrame(
            scroll,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        rules_card.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        rules_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            rules_card,
            text="当前分类规则预览与自定义编辑",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=theme.COLOR_TEXT,
        ).grid(row=0, column=0, padx=16, pady=(14, 8), sticky="w")

        # 自定义新增/更新输入区
        editor = ctk.CTkFrame(rules_card, fg_color=theme.COLOR_SURFACE_MUTED, corner_radius=theme.RADIUS_BTN)
        editor.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 10))
        editor.grid_columnconfigure(1, weight=1)

        self.custom_cat_entry = ctk.CTkEntry(
            editor, width=140, height=32, corner_radius=theme.RADIUS_BADGE, placeholder_text="分类名，如：发票"
        )
        self.custom_cat_entry.grid(row=0, column=0, padx=(10, 6), pady=10)
        self.custom_ext_entry = ctk.CTkEntry(
            editor,
            height=32,
            corner_radius=theme.RADIUS_BADGE,
            placeholder_text="扩展名（空格或逗号分隔），如：pdf ofd xlsx",
        )
        self.custom_ext_entry.grid(row=0, column=1, padx=4, pady=10, sticky="ew")
        ctk.CTkButton(
            editor,
            text="添加 / 更新",
            width=96,
            height=32,
            corner_radius=theme.RADIUS_BADGE,
            fg_color=theme.COLOR_PRIMARY,
            hover_color=theme.COLOR_PRIMARY_HOVER,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._add_or_update_custom_rule,
        ).grid(row=0, column=2, padx=(6, 10), pady=10)

        self.rules_list_frame = ctk.CTkFrame(rules_card, fg_color="transparent")
        self.rules_list_frame.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 14))
        self.rules_list_frame.grid_columnconfigure(1, weight=1)

        # ---- 卡片 4：运行环境（.env 状态）----
        env_card = ctk.CTkFrame(
            scroll,
            fg_color=theme.COLOR_SURFACE,
            corner_radius=theme.RADIUS_CARD,
            border_width=1,
            border_color=theme.COLOR_BORDER,
        )
        env_card.grid(row=3, column=0, sticky="ew")
        env_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            env_card, text="AI 与本地环境（来自 .env）", font=ctk.CTkFont(size=14, weight="bold"), text_color=theme.COLOR_TEXT
        ).grid(row=0, column=0, columnspan=2, padx=16, pady=(14, 10), sticky="w")

        rows = [
            ("离线 Mock 模式", "开启（零外部依赖）" if self.config.mock_mode else "关闭（允许调用 AI）"),
            ("DeepSeek 地址", self.config.ai_base_url),
            ("模型名称", self.config.ai_model),
            ("API Key 状态", "已配置" if self.config.has_valid_ai_key else "未配置（自动降级本地规则）"),
            ("本地数据库", str(self.config.db_path)),
            ("偏好设置文件", str(self.config.settings_path)),
        ]
        for idx, (label, val) in enumerate(rows, start=1):
            ctk.CTkLabel(
                env_card, text=label, font=ctk.CTkFont(size=12), text_color=theme.COLOR_TEXT_SECONDARY
            ).grid(row=idx, column=0, padx=16, pady=4, sticky="w")
            ctk.CTkLabel(
                env_card, text=val, font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.COLOR_TEXT
            ).grid(row=idx, column=1, padx=16, pady=4, sticky="w")
        ctk.CTkLabel(
            env_card,
            text="提示：修改根目录 .env 并重启软件即可切换 API。AI 模式仅上传文件名元信息，不读取文件内容。",
            font=ctk.CTkFont(size=11),
            text_color=theme.COLOR_TEXT_MUTED,
        ).grid(row=len(rows) + 1, column=0, columnspan=2, padx=16, pady=(6, 14), sticky="w")

        self._refresh_settings_rules_ui()
        return page

    def _save_general_settings(self) -> None:
        self.user_settings.appearance_mode = self.pref_appearance_var.get()  # type: ignore[assignment]
        self.user_settings.default_organize_mode = self.pref_mode_var.get()  # type: ignore[assignment]
        self.user_settings.include_subdirs = bool(self.pref_subdirs_var.get())
        self.user_settings.detect_duplicates = bool(self.pref_dup_var.get())
        self.user_settings.auto_export_format = self.pref_export_var.get()  # type: ignore[assignment]
        self.user_settings.save(self.config.settings_path)

        ctk.set_appearance_mode(self.user_settings.appearance_mode)
        if self.user_settings.appearance_mode == "Dark":
            self.theme_switch.select()
        else:
            self.theme_switch.deselect()
        self.mode_var.set(self.user_settings.default_organize_mode)
        messagebox.showinfo("已保存", "常规设置已保存到本地。")

    def _reset_all_settings(self) -> None:
        if not messagebox.askyesno("恢复默认", "确定将常规设置和自定义规则恢复为默认值吗？"):
            return
        self.user_settings = UserSettings()
        self.user_settings.save(self.config.settings_path)
        self.pref_appearance_var.set(self.user_settings.appearance_mode)
        self.pref_mode_var.set(self.user_settings.default_organize_mode)
        self.pref_subdirs_var.set(self.user_settings.include_subdirs)
        self.pref_dup_var.set(self.user_settings.detect_duplicates)
        self.pref_export_var.set(self.user_settings.auto_export_format)
        self.mode_var.set(self.user_settings.default_organize_mode)
        ctk.set_appearance_mode(self.user_settings.appearance_mode)
        self._refresh_settings_rules_ui()
        messagebox.showinfo("已恢复", "已恢复为默认设置。")

    def _select_rule_profile(self, profile_key: str) -> None:
        self.user_settings.active_profile = profile_key  # type: ignore[assignment]
        self.user_settings.save(self.config.settings_path)
        self._refresh_settings_rules_ui()

    def _copy_profile_to_custom(self) -> None:
        base_key = self.user_settings.active_profile
        if base_key == "custom":
            messagebox.showinfo("提示", "当前已在自定义规则模式，可直接编辑下方规则。")
            return
        self.user_settings.custom_categories = clone_profile_categories(base_key)
        self.user_settings.active_profile = "custom"
        self.user_settings.save(self.config.settings_path)
        self._refresh_settings_rules_ui()
        messagebox.showinfo("已复制", f"已将「{RULE_PROFILES[base_key]['label']}」复制到自定义区，你可以自由增删修改。")

    def _add_or_update_custom_rule(self) -> None:
        cat_name = self.custom_cat_entry.get().strip()
        raw_exts = self.custom_ext_entry.get().strip()
        if not cat_name:
            messagebox.showwarning("提示", "请输入分类名称（例如：发票、论文、设计稿）。")
            return
        exts = parse_extensions(raw_exts)
        if not exts:
            messagebox.showwarning("提示", "请输入至少一个有效扩展名（例如：pdf docx 或 .jpg）。")
            return

        if self.user_settings.active_profile != "custom":
            self.user_settings.custom_categories = clone_profile_categories(self.user_settings.active_profile)
            self.user_settings.active_profile = "custom"

        self.user_settings.custom_categories[cat_name] = exts
        self.user_settings.save(self.config.settings_path)
        self.custom_cat_entry.delete(0, "end")
        self.custom_ext_entry.delete(0, "end")
        self._refresh_settings_rules_ui()

    def _load_rule_into_editor(self, cat_name: str, exts: tuple[str, ...]) -> None:
        self.custom_cat_entry.delete(0, "end")
        self.custom_cat_entry.insert(0, cat_name)
        self.custom_ext_entry.delete(0, "end")
        self.custom_ext_entry.insert(0, " ".join(exts))

    def _delete_custom_rule(self, cat_name: str) -> None:
        if self.user_settings.active_profile != "custom":
            self.user_settings.custom_categories = clone_profile_categories(self.user_settings.active_profile)
            self.user_settings.active_profile = "custom"
        self.user_settings.custom_categories.pop(cat_name, None)
        self.user_settings.save(self.config.settings_path)
        self._refresh_settings_rules_ui()

    def _refresh_settings_rules_ui(self) -> None:
        active_key = self.user_settings.active_profile
        for key, btn in self.profile_buttons.items():
            if key == active_key:
                btn.configure(fg_color=theme.NAV_ACTIVE_BG, text_color=theme.NAV_ACTIVE_FG, border_color=theme.COLOR_PRIMARY)
            else:
                btn.configure(fg_color=theme.COLOR_SURFACE_MUTED, text_color=theme.COLOR_TEXT_SECONDARY, border_color=theme.COLOR_BORDER)

        profile = RULE_PROFILES[active_key]
        self.profile_desc_label.configure(text=f"当前画像：{profile['label']} — {profile['description']}")

        for w in self.rules_list_frame.winfo_children():
            w.destroy()

        active_categories = self.user_settings.get_active_categories()
        for row_idx, (cat, exts) in enumerate(active_categories.items()):
            _make_badge(self.rules_list_frame, cat, theme.BADGE_NEUTRAL_BG, theme.BADGE_NEUTRAL_FG).grid(
                row=row_idx, column=0, padx=(0, 8), pady=4, sticky="w"
            )
            ctk.CTkLabel(
                self.rules_list_frame,
                text="  ".join(exts),
                font=ctk.CTkFont(size=12),
                text_color=theme.COLOR_TEXT_SECONDARY,
                anchor="w",
            ).grid(row=row_idx, column=1, padx=4, pady=4, sticky="w")
            ctk.CTkButton(
                self.rules_list_frame,
                text="编辑",
                width=48,
                height=24,
                corner_radius=theme.RADIUS_BADGE,
                fg_color="transparent",
                hover_color=theme.COLOR_SURFACE_MUTED,
                text_color=theme.NAV_ACTIVE_FG,
                font=ctk.CTkFont(size=11),
                command=lambda c=cat, e=exts: self._load_rule_into_editor(c, e),
            ).grid(row=row_idx, column=2, padx=(4, 2), pady=4)
            ctk.CTkButton(
                self.rules_list_frame,
                text="删除",
                width=48,
                height=24,
                corner_radius=theme.RADIUS_BADGE,
                fg_color="transparent",
                hover_color=theme.BADGE_ERROR_BG,
                text_color=theme.BADGE_ERROR_FG,
                font=ctk.CTkFont(size=11),
                command=lambda c=cat: self._delete_custom_rule(c),
            ).grid(row=row_idx, column=3, padx=(2, 0), pady=4)

    # =========================================================================
    # 交互逻辑：扫描
    # =========================================================================
    def _choose_dir(self) -> None:
        chosen = filedialog.askdirectory(title="选择待整理目录")
        if chosen:
            self.dir_entry.delete(0, "end")
            self.dir_entry.insert(0, chosen)

    def _start_scan(self) -> None:
        raw_path = self.dir_entry.get().strip()
        if not raw_path:
            messagebox.showwarning("提示", "请先选择一个文件夹。")
            return
        target = Path(raw_path)
        self.scan_btn.configure(state="disabled", text="扫描中...")
        self._render_scan_empty(f"正在后台扫描：{target} ...")

        include_subdirs = self.user_settings.include_subdirs
        detect_duplicates = self.user_settings.detect_duplicates

        def worker() -> None:
            try:
                result = scan_directory(
                    target,
                    include_subdirs=include_subdirs,
                    detect_duplicates=detect_duplicates,
                )
                self.after(0, lambda: self._on_scan_done(result))
            except Exception as exc:  # noqa: BLE001
                err_msg = str(exc)
                self.after(0, lambda m=err_msg: self._on_scan_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_done(self, result: ScanResult) -> None:
        self.scan_btn.configure(state="normal", text="开始扫描")
        self.selected_dir = result.root_dir
        self.last_scan = result

        self.kpi_labels["files"].configure(text=str(result.total_files))
        self.kpi_labels["size"].configure(text=_format_size(result.total_size_bytes))
        self.kpi_labels["dup_groups"].configure(text=str(len(result.duplicate_groups)))
        self.kpi_labels["reclaim"].configure(text=_format_size(result.reclaimable_bytes))

        for w in self.scan_scroll.winfo_children():
            w.destroy()

        if not result.extension_counts:
            self._render_scan_empty("该目录为空或未发现可整理的文件。")
            return

        max_count = max(result.extension_counts.values())
        for row_idx, (ext, count) in enumerate(result.extension_counts.items()):
            ctk.CTkLabel(
                self.scan_scroll,
                text=ext,
                width=96,
                anchor="w",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=theme.COLOR_TEXT,
            ).grid(row=row_idx, column=0, padx=(8, 10), pady=6, sticky="w")

            bar = ctk.CTkProgressBar(
                self.scan_scroll,
                height=10,
                corner_radius=5,
                progress_color=theme.COLOR_PRIMARY,
                fg_color=theme.COLOR_SURFACE_MUTED,
            )
            bar.set(count / max_count)
            bar.grid(row=row_idx, column=1, padx=4, pady=6, sticky="ew")

            ctk.CTkLabel(
                self.scan_scroll,
                text=f"{count} 个",
                width=64,
                anchor="e",
                font=ctk.CTkFont(size=12),
                text_color=theme.COLOR_TEXT_SECONDARY,
            ).grid(row=row_idx, column=2, padx=(10, 8), pady=6, sticky="e")

        if result.errors:
            err_row = len(result.extension_counts)
            _make_badge(
                self.scan_scroll,
                f"跳过 {len(result.errors)} 个无法读取的文件",
                theme.BADGE_ERROR_BG,
                theme.BADGE_ERROR_FG,
            ).grid(row=err_row, column=0, columnspan=3, padx=8, pady=(12, 4), sticky="w")

    def _on_scan_error(self, message: str) -> None:
        self.scan_btn.configure(state="normal", text="开始扫描")
        self._render_scan_empty(f"扫描失败：{message}")
        messagebox.showerror("扫描失败", message)

    # =========================================================================
    # 交互逻辑：预览、筛选、审批与执行
    # =========================================================================
    def _choose_target_dir(self) -> None:
        chosen = filedialog.askdirectory(title="选择整理后存放位置（或现有图书馆目录）")
        if chosen:
            self.target_dir_entry.delete(0, "end")
            self.target_dir_entry.insert(0, chosen)

    def _clear_target_dir(self) -> None:
        self.target_dir_entry.delete(0, "end")

    def _filtered_plans(self) -> list[PlanItem]:
        """按当前状态筛选标签与搜索关键词过滤整理方案。"""
        keyword = self.search_var.get().strip().lower()
        items: list[PlanItem] = []
        for p in self.current_plans:
            if self.preview_filter == "move" and (p.action != "move" or p.requires_new_dir):
                continue
            if self.preview_filter == "approval" and not p.requires_new_dir:
                continue
            if self.preview_filter == "dup" and p.action != "quarantine_duplicate":
                continue
            if keyword:
                haystack = f"{p.source_path.name} {p.category} {p.reason}".lower()
                if keyword not in haystack:
                    continue
            items.append(p)
        return items

    def _set_preview_filter(self, key: str) -> None:
        self.preview_filter = key
        self.preview_limit = theme.PREVIEW_PAGE_SIZE
        for name, btn in self.filter_buttons.items():
            if name == key:
                btn.configure(fg_color=theme.NAV_ACTIVE_BG, text_color=theme.NAV_ACTIVE_FG)
            else:
                btn.configure(fg_color=theme.COLOR_SURFACE, text_color=theme.COLOR_TEXT_SECONDARY)
        self._render_preview()

    def _reset_limit_and_render(self) -> None:
        self.preview_limit = theme.PREVIEW_PAGE_SIZE
        self._render_preview()

    def _toggle_filtered_selection(self, selected: bool) -> None:
        for p in self._filtered_plans():
            p.selected = selected
            if p.requires_new_dir:
                p.user_approved = selected
        self._render_preview()

    def _render_preview(self, notice: str | None = None) -> None:
        """渲染现代卡片式预览列表（带状态徽章、勾选框与分页）。"""
        if notice is not None:
            self._last_notice = notice
        if not self.last_scan:
            return

        out_root = self.target_dir or self.last_scan.root_dir
        pending_new_dirs = sorted(
            {p.category for p in self.current_plans if p.requires_new_dir and not p.user_approved}
        )
        if pending_new_dirs:
            self.approval_label.configure(
                text=f"待请示：图书馆缺少目录「{'、'.join(pending_new_dirs)}」（默认跳过）"
            )
            self.approval_bar.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        else:
            self.approval_bar.grid_forget()

        selected_count = sum(1 for p in self.current_plans if p.selected)
        self.notice_bar.configure(
            text=f"{self._last_notice}  ·  共 {len(self.current_plans)} 项，已勾选 {selected_count} 项"
        )

        # 更新筛选标签计数
        counts = {
            "all": len(self.current_plans),
            "move": sum(1 for p in self.current_plans if p.action == "move" and not p.requires_new_dir),
            "approval": sum(1 for p in self.current_plans if p.requires_new_dir),
            "dup": sum(1 for p in self.current_plans if p.action == "quarantine_duplicate"),
        }
        labels = {"all": "全部", "move": "常规", "approval": "需请示", "dup": "重复"}
        for key, btn in self.filter_buttons.items():
            btn.configure(text=f"{labels[key]} {counts[key]}")

        for w in self.preview_scroll.winfo_children():
            w.destroy()

        filtered = self._filtered_plans()
        if not filtered:
            self._render_preview_empty("当前筛选条件下没有匹配的文件。")
            return

        visible = filtered[: self.preview_limit]
        for idx, plan in enumerate(visible):
            self._render_plan_row(idx, plan, out_root)

        remaining = len(filtered) - len(visible)
        if remaining > 0:
            ctk.CTkButton(
                self.preview_scroll,
                text=f"显示更多（还有 {remaining} 项未展开）",
                height=34,
                corner_radius=theme.RADIUS_BTN,
                fg_color=theme.COLOR_SURFACE_MUTED,
                hover_color=theme.COLOR_BORDER,
                text_color=theme.COLOR_TEXT,
                command=self._load_more_preview,
            ).grid(row=len(visible), column=0, pady=12)

    def _load_more_preview(self) -> None:
        self.preview_limit += theme.PREVIEW_PAGE_SIZE
        self._render_preview()

    def _render_plan_row(self, row_idx: int, plan: PlanItem, out_root: Path) -> None:
        assert self.last_scan is not None
        row = ctk.CTkFrame(
            self.preview_scroll,
            fg_color=theme.COLOR_BG,
            corner_radius=theme.RADIUS_BTN,
            border_width=1,
            border_color=theme.BADGE_WARN_FG if (plan.requires_new_dir and not plan.user_approved) else theme.COLOR_BORDER,
        )
        row.grid(row=row_idx, column=0, sticky="ew", padx=2, pady=3)
        row.grid_columnconfigure(1, weight=1)

        var = ctk.BooleanVar(value=plan.selected)

        def on_toggle(p: PlanItem = plan, v: ctk.BooleanVar = var) -> None:
            checked = v.get()
            p.selected = checked
            if p.requires_new_dir:
                p.user_approved = checked
            self._render_preview()

        ctk.CTkCheckBox(
            row,
            text="",
            width=24,
            variable=var,
            checkbox_width=18,
            checkbox_height=18,
            command=on_toggle,
        ).grid(row=0, column=0, rowspan=2, padx=(10, 4), pady=10)

        rel_src = plan.source_path.relative_to(self.last_scan.root_dir)
        try:
            rel_dst = plan.target_path.relative_to(out_root)
        except ValueError:
            rel_dst = plan.target_path

        ctk.CTkLabel(
            row,
            text=f"{plan.source_path.name}   ({_format_size(plan.size_bytes)})",
            anchor="w",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=theme.COLOR_TEXT,
        ).grid(row=0, column=1, padx=4, pady=(8, 0), sticky="w")

        ctk.CTkLabel(
            row,
            text=f"{rel_src}  →  {rel_dst}",
            anchor="w",
            font=ctk.CTkFont(size=11),
            text_color=theme.COLOR_TEXT_SECONDARY,
        ).grid(row=1, column=1, padx=4, pady=(0, 8), sticky="w")

        # 右侧状态徽章
        if plan.requires_new_dir and not plan.user_approved:
            badge_text, bg, fg = "需请示新建", theme.BADGE_WARN_BG, theme.BADGE_WARN_FG
        elif plan.requires_new_dir and plan.user_approved:
            badge_text, bg, fg = "已批准新建", theme.BADGE_AI_BG, theme.BADGE_AI_FG
        elif plan.action == "quarantine_duplicate":
            badge_text, bg, fg = "重复隔离", theme.BADGE_DUP_BG, theme.BADGE_DUP_FG
        elif plan.source == "ai":
            badge_text, bg, fg = "AI 建议", theme.BADGE_AI_BG, theme.BADGE_AI_FG
        else:
            badge_text, bg, fg = plan.category, theme.BADGE_MATCH_BG, theme.BADGE_MATCH_FG

        _make_badge(row, badge_text, bg, fg).grid(row=0, column=2, rowspan=2, padx=12, pady=10, sticky="e")

    def _set_new_dir_approval(self, approved: bool) -> None:
        if not self.current_plans or not self.last_scan:
            return
        for p in self.current_plans:
            if p.requires_new_dir:
                p.user_approved = approved
                p.selected = approved
        notice = "已批准新建缺失目录，执行时将自动创建。" if approved else "已设为跳过所有需新建目录的文件。"
        self._render_preview(notice)

    def _generate_plan(self) -> None:
        if not self.last_scan:
            messagebox.showwarning("提示", "请先在「扫描与体检」页完成目录扫描。")
            return

        raw_target = self.target_dir_entry.get().strip()
        target_path = Path(raw_target) if raw_target else None
        try:
            resolved_target = validate_target_directory(self.last_scan.root_dir, target_path)
        except ValueError as exc:
            messagebox.showerror("目标目录无效", str(exc))
            return

        active_categories = self.user_settings.get_active_categories()
        profile_label = RULE_PROFILES[self.user_settings.active_profile]["label"]
        self.target_dir = resolved_target
        if self.library_mode_var.get():
            if not raw_target:
                messagebox.showwarning("提示", "开启「图书馆模式」时，请先选择现有的图书馆目标目录。")
                return
            try:
                profile = scan_library(resolved_target)
            except OSError as exc:
                messagebox.showerror("无法读取图书馆目录", str(exc))
                return
            plans = generate_library_plan(self.last_scan, profile, categories=active_categories)
            cat_names = "、".join(c.name for c in profile.categories) or "空目录"
            notice = f"图书馆模式（画像：{profile_label}）· 已识别：{cat_names}"
        else:
            plans = generate_rule_plan(
                self.last_scan,
                mode=self.mode_var.get(),  # type: ignore[arg-type]
                categories=active_categories,
                target_root=resolved_target,
            )
            notice = f"已按「{profile_label}」/ {self.mode_var.get()} 规则生成方案"

        if self.use_ai_var.get():
            ai_res = enhance_plan_with_ai(plans, self.config, root_dir=resolved_target)
            plans = ai_res.plans
            notice = f"{notice} · {ai_res.notice}"

        self.current_plans = plans
        self.preview_filter = "all"
        self.preview_limit = theme.PREVIEW_PAGE_SIZE
        self._set_preview_filter("all")
        self._render_preview(notice)

    def _execute_current_plan(self) -> None:
        if not self.selected_dir or not self.current_plans:
            messagebox.showwarning("提示", "请先生成预览方案。")
            return
        selected_count = sum(1 for p in self.current_plans if p.selected)
        if selected_count == 0:
            messagebox.showinfo("提示", "当前没有已勾选待执行的文件（如需新建目录请先点击「批准新建缺失目录」）。")
            return
        if not messagebox.askyesno("确认执行", f"将安全移动 {selected_count} 个文件（可随时撤销），是否继续？"):
            return

        self.exec_btn.configure(state="disabled", text="执行中...")
        root_dir = self.selected_dir
        plans_snapshot = list(self.current_plans)

        export_fmt = self.user_settings.auto_export_format

        def worker() -> None:
            report = execute_plan(root_dir, plans_snapshot, db=self.db)
            exported: list[str] = []
            if export_fmt in ("markdown", "both"):
                md_path = self.config.data_dir / f"report_{report.batch_id}.md"
                export_markdown_report(report, md_path)
                exported.append(str(md_path))
            if export_fmt in ("csv", "both"):
                csv_path = self.config.data_dir / f"report_{report.batch_id}.csv"
                export_csv_report(report, csv_path)
                exported.append(str(csv_path))
            summary_path = "；".join(exported) if exported else "（已在设置中关闭自动导出）"
            self.after(0, lambda: self._on_execute_done(report, summary_path))

        threading.Thread(target=worker, daemon=True).start()

    def _on_execute_done(self, report: ExecutionReport, report_summary: str) -> None:
        self.exec_btn.configure(state="normal", text="安全执行整理")
        self.last_report = report
        self.current_plans = []
        self.approval_bar.grid_forget()
        self._render_preview_empty("本次整理已完成！可前往「历史与撤销」查看记录或一键回滚。")
        messagebox.showinfo(
            "执行完成",
            f"批次 {report.batch_id} 完成！\n"
            f"成功：{report.success_count} | 跳过：{report.skipped_count} | 失败：{report.failed_count}\n"
            f"报告输出：{report_summary}",
        )
        self._show_page("history")

    # =========================================================================
    # 交互逻辑：历史与撤销
    # =========================================================================
    def _refresh_history(self) -> None:
        for widget in self.history_scroll.winfo_children():
            widget.destroy()

        batches = self.db.list_batches()
        if not batches:
            ctk.CTkLabel(
                self.history_scroll,
                text="暂无整理记录。执行一次整理后会在此显示回滚卡片。",
                text_color=theme.COLOR_TEXT_SECONDARY,
                font=ctk.CTkFont(size=13),
            ).grid(row=0, column=0, padx=16, pady=48)
            return

        for idx, batch in enumerate(batches):
            card = ctk.CTkFrame(
                self.history_scroll,
                fg_color=theme.COLOR_BG,
                corner_radius=theme.RADIUS_BTN,
                border_width=1,
                border_color=theme.COLOR_BORDER,
            )
            card.grid(row=idx, column=0, sticky="ew", padx=12, pady=6)
            card.grid_columnconfigure(1, weight=1)

            if batch["is_undone"]:
                badge = _make_badge(card, "已撤销", theme.BADGE_NEUTRAL_BG, theme.BADGE_NEUTRAL_FG)
            else:
                badge = _make_badge(card, "可撤销", theme.BADGE_MATCH_BG, theme.BADGE_MATCH_FG)
            badge.grid(row=0, column=0, rowspan=2, padx=(14, 8), pady=12)

            title = f"批次 {batch['batch_id']}   ·   成功 {batch['success_count']}  跳过 {batch['skipped_count']}  失败 {batch['failed_count']}"
            sub = f"{batch['root_dir']}   ({batch['created_at']})"
            ctk.CTkLabel(
                card, text=title, anchor="w", font=ctk.CTkFont(size=13, weight="bold"), text_color=theme.COLOR_TEXT
            ).grid(row=0, column=1, padx=4, pady=(10, 2), sticky="w")
            ctk.CTkLabel(
                card, text=sub, anchor="w", font=ctk.CTkFont(size=11), text_color=theme.COLOR_TEXT_SECONDARY
            ).grid(row=1, column=1, padx=4, pady=(0, 10), sticky="w")

            if not batch["is_undone"]:
                ctk.CTkButton(
                    card,
                    text="一键撤销",
                    width=88,
                    height=30,
                    corner_radius=theme.RADIUS_BADGE,
                    fg_color=theme.BADGE_ERROR_BG,
                    hover_color=theme.COLOR_BORDER,
                    text_color=theme.BADGE_ERROR_FG,
                    font=ctk.CTkFont(size=12, weight="bold"),
                    command=lambda bid=batch["batch_id"]: self._handle_undo(bid),
                ).grid(row=0, column=2, rowspan=2, padx=14, pady=12)

    def _handle_undo(self, batch_id: str) -> None:
        if not messagebox.askyesno("确认撤销", f"确定将批次 {batch_id} 的所有文件还原回原位置吗？"):
            return
        res = undo_batch(batch_id, self.db)
        messagebox.showinfo(
            "撤销完成",
            f"已还原：{res['restored']} 个\n原位冲突跳过：{res['conflicts']} 个\n文件缺失：{res['missing']} 个",
        )
        self._refresh_history()
