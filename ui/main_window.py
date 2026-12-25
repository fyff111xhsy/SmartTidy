"""SmartTidy 主窗口与侧边栏导航骨架（成员 B 可在此基础上拆分各子视图）。"""

from __future__ import annotations

import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.ai_planner import enhance_plan_with_ai
from core.config import AppConfig
from core.db import HistoryDB
from core.executor import execute_plan, undo_batch
from core.models import ExecutionReport, PlanItem, ScanResult
from core.reporter import export_markdown_report
from core.rules import generate_rule_plan
from core.scanner import scan_directory


def _format_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{num_bytes} B"


class MainWindow(ctk.CTk):
    """SmartTidy 桌面主窗口。"""

    def __init__(self, config: AppConfig, db: HistoryDB) -> None:
        super().__init__()
        self.config = config
        self.db = db

        self.title("SmartTidy - 智能文件整理与批量归档助手")
        self.geometry("980x640")
        self.minsize(820, 520)

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self.selected_dir: Path | None = None
        self.last_scan: ScanResult | None = None
        self.current_plans: list[PlanItem] = []
        self.last_report: ExecutionReport | None = None

        self._build_layout()
        self._show_page("scan")

    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # 左侧导航栏
        sidebar = ctk.CTkFrame(self, width=180, corner_radius=0)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_rowconfigure(6, weight=1)

        ctk.CTkLabel(
            sidebar,
            text="SmartTidy",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, padx=20, pady=(24, 6))

        mode_label = "离线 Mock 模式" if self.config.mock_mode else f"AI: {self.config.ai_model}"
        ctk.CTkLabel(
            sidebar,
            text=mode_label,
            font=ctk.CTkFont(size=12),
            text_color="gray",
        ).grid(row=1, column=0, padx=20, pady=(0, 20))

        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("scan", "扫描与体检"),
            ("preview", "预览与执行"),
            ("history", "历史与撤销"),
            ("settings", "规则与设置"),
        ]
        for idx, (key, text) in enumerate(nav_items, start=2):
            btn = ctk.CTkButton(
                sidebar,
                text=text,
                anchor="w",
                command=lambda k=key: self._show_page(k),
            )
            btn.grid(row=idx, column=0, padx=16, pady=6, sticky="ew")
            self.nav_buttons[key] = btn

        # 右侧主内容区
        self.content = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=20, pady=20)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(1, weight=1)

        self.pages: dict[str, ctk.CTkFrame] = {
            "scan": self._build_scan_page(),
            "preview": self._build_preview_page(),
            "history": self._build_history_page(),
            "settings": self._build_settings_page(),
        }

    def _show_page(self, key: str) -> None:
        for frame in self.pages.values():
            frame.grid_forget()
        self.pages[key].grid(row=0, column=0, rowspan=2, sticky="nsew")
        if key == "history":
            self._refresh_history()

    # ---------- 页面 1：扫描与体检 ----------
    def _build_scan_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(page, text="1. 选择文件夹并扫描体检", font=ctk.CTkFont(size=20, weight="bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 12)
        )

        bar = ctk.CTkFrame(page)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        bar.grid_columnconfigure(0, weight=1)

        self.dir_entry = ctk.CTkEntry(bar, placeholder_text="请选择待整理的测试文件夹...")
        self.dir_entry.grid(row=0, column=0, padx=12, pady=12, sticky="ew")

        ctk.CTkButton(bar, text="浏览...", width=90, command=self._choose_dir).grid(
            row=0, column=1, padx=(0, 8), pady=12
        )
        self.scan_btn = ctk.CTkButton(bar, text="开始扫描", width=110, command=self._start_scan)
        self.scan_btn.grid(row=0, column=2, padx=(0, 12), pady=12)

        self.scan_summary = ctk.CTkTextbox(page, font=ctk.CTkFont(size=13))
        self.scan_summary.grid(row=2, column=0, sticky="nsew")
        self.scan_summary.insert("end", "提示：请先运行 `python scripts/generate_demo_files.py` 生成测试目录，切勿直接操作桌面。\n")
        return page

    # ---------- 页面 2：预览与执行 ----------
    def _build_preview_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(page, text="2. 预览整理方案并安全执行", font=ctk.CTkFont(size=20, weight="bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 12)
        )

        actions = ctk.CTkFrame(page)
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 12))

        self.mode_var = ctk.StringVar(value="type")
        ctk.CTkOptionMenu(actions, variable=self.mode_var, values=["type", "month", "hybrid"], width=110).pack(
            side="left", padx=12, pady=10
        )
        self.use_ai_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(actions, text="启用 AI 优化（无 Key 自动降级）", variable=self.use_ai_var).pack(
            side="left", padx=8, pady=10
        )
        ctk.CTkButton(actions, text="生成预览方案", command=self._generate_plan).pack(side="left", padx=8, pady=10)
        ctk.CTkButton(
            actions, text="安全执行整理", fg_color="#1f6aa5", command=self._execute_current_plan
        ).pack(side="right", padx=12, pady=10)

        self.preview_box = ctk.CTkTextbox(page, font=ctk.CTkFont(size=12))
        self.preview_box.grid(row=2, column=0, sticky="nsew")
        self.preview_box.insert("end", "尚未生成整理方案。请先在“扫描与体检”页扫描目录，再点击“生成预览方案”。\n")
        return page

    # ---------- 页面 3：历史与撤销 ----------
    def _build_history_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(page, text="3. 历史批次与一键撤销", font=ctk.CTkFont(size=20, weight="bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 12)
        )

        self.history_scroll = ctk.CTkScrollableFrame(page)
        self.history_scroll.grid(row=1, column=0, sticky="nsew")
        self.history_scroll.grid_columnconfigure(0, weight=1)
        return page

    # ---------- 页面 4：规则与设置 ----------
    def _build_settings_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(page, text="4. 规则与配置状态", font=ctk.CTkFont(size=20, weight="bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 12)
        )

        info = (
            f"• 当前 MOCK_MODE：{self.config.mock_mode}\n"
            f"• DeepSeek Base URL：{self.config.ai_base_url}\n"
            f"• 模型名称：{self.config.ai_model}\n"
            f"• API Key 已配置：{'是' if self.config.has_valid_ai_key else '否（自动降级为本地规则）'}\n"
            f"• 本地数据库：{self.config.db_path}\n\n"
            "如需修改，请编辑项目根目录下的 `.env` 文件并重启程序。"
        )
        ctk.CTkLabel(page, text=info, justify="left", anchor="w", font=ctk.CTkFont(size=13)).grid(
            row=1, column=0, sticky="w", padx=8, pady=8
        )
        return page

    # ---------- 交互逻辑 ----------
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
        self.scan_summary.delete("1.0", "end")
        self.scan_summary.insert("end", f"正在后台扫描：{target} ...\n")

        def worker() -> None:
            try:
                result = scan_directory(target)
                self.after(0, lambda: self._on_scan_done(result))
            except Exception as exc:  # noqa: BLE001
                err_msg = str(exc)
                self.after(0, lambda m=err_msg: self._on_scan_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_done(self, result: ScanResult) -> None:
        self.scan_btn.configure(state="normal", text="开始扫描")
        self.selected_dir = result.root_dir
        self.last_scan = result

        lines = [
            f"扫描目录：{result.root_dir}",
            f"文件总数：{result.total_files}",
            f"总大小：{_format_size(result.total_size_bytes)}",
            f"重复文件组：{len(result.duplicate_groups)} 组（可整理隔离空间：{_format_size(result.reclaimable_bytes)}）",
            "",
            "扩展名分布：",
        ]
        for ext, count in result.extension_counts.items():
            lines.append(f"  - {ext}: {count} 个")
        if result.errors:
            lines.append("\n异常/跳过提示：")
            lines.extend(f"  ! {e}" for e in result.errors[:10])

        self.scan_summary.delete("1.0", "end")
        self.scan_summary.insert("end", "\n".join(lines))

    def _on_scan_error(self, message: str) -> None:
        self.scan_btn.configure(state="normal", text="开始扫描")
        messagebox.showerror("扫描失败", message)

    def _generate_plan(self) -> None:
        if not self.last_scan:
            messagebox.showwarning("提示", "请先完成目录扫描。")
            return
        plans = generate_rule_plan(self.last_scan, mode=self.mode_var.get())  # type: ignore[arg-type]
        notice = "已使用本地规则生成方案。"
        if self.use_ai_var.get():
            ai_res = enhance_plan_with_ai(plans, self.config, root_dir=self.last_scan.root_dir)
            plans = ai_res.plans
            notice = ai_res.notice

        self.current_plans = plans
        self.preview_box.delete("1.0", "end")
        self.preview_box.insert("end", f"{notice}\n共 {len(plans)} 项待处理：\n\n")
        for idx, p in enumerate(plans, start=1):
            rel_src = p.source_path.relative_to(self.last_scan.root_dir)
            rel_dst = p.target_path.relative_to(self.last_scan.root_dir)
            self.preview_box.insert("end", f"{idx:03d}. [{p.source}/{p.action}] {rel_src}  →  {rel_dst}\n")

    def _execute_current_plan(self) -> None:
        if not self.selected_dir or not self.current_plans:
            messagebox.showwarning("提示", "请先生成预览方案。")
            return
        if not messagebox.askyesno("确认执行", f"将安全移动 {len(self.current_plans)} 个文件（可随时撤销），是否继续？"):
            return
        report = execute_plan(self.selected_dir, self.current_plans, db=self.db)
        self.last_report = report
        report_path = self.config.data_dir / f"report_{report.batch_id}.md"
        export_markdown_report(report, report_path)
        self.current_plans = []
        messagebox.showinfo(
            "执行完成",
            f"批次 {report.batch_id} 完成！\n成功：{report.success_count} | 跳过：{report.skipped_count} | 失败：{report.failed_count}\n"
            f"报告已导出至：{report_path}",
        )
        self._show_page("history")

    def _refresh_history(self) -> None:
        for widget in self.history_scroll.winfo_children():
            widget.destroy()

        batches = self.db.list_batches()
        if not batches:
            ctk.CTkLabel(self.history_scroll, text="暂无整理记录。", text_color="gray").grid(
                row=0, column=0, padx=12, pady=20
            )
            return

        for idx, batch in enumerate(batches):
            card = ctk.CTkFrame(self.history_scroll)
            card.grid(row=idx, column=0, sticky="ew", padx=8, pady=6)
            card.grid_columnconfigure(0, weight=1)

            status_text = "已撤销" if batch["is_undone"] else "可撤销"
            title = f"批次 {batch['batch_id']}  |  {status_text}  |  成功 {batch['success_count']} / 失败 {batch['failed_count']}"
            sub = f"目录：{batch['root_dir']}  （{batch['created_at']}）"

            ctk.CTkLabel(card, text=title, anchor="w", font=ctk.CTkFont(size=13, weight="bold")).grid(
                row=0, column=0, padx=12, pady=(8, 2), sticky="w"
            )
            ctk.CTkLabel(card, text=sub, anchor="w", font=ctk.CTkFont(size=11), text_color="gray").grid(
                row=1, column=0, padx=12, pady=(0, 8), sticky="w"
            )
            if not batch["is_undone"]:
                ctk.CTkButton(
                    card,
                    text="一键撤销",
                    width=90,
                    fg_color="#a83232",
                    hover_color="#872424",
                    command=lambda bid=batch["batch_id"]: self._handle_undo(bid),
                ).grid(row=0, column=1, rowspan=2, padx=12, pady=8)

    def _handle_undo(self, batch_id: str) -> None:
        if not messagebox.askyesno("确认撤销", f"确定要将批次 {batch_id} 的文件还原回原位置吗？"):
            return
        res = undo_batch(batch_id, self.db)
        messagebox.showinfo(
            "撤销完成",
            f"已还原：{res['restored']} 个\n原位冲突跳过：{res['conflicts']} 个\n文件缺失：{res['missing']} 个",
        )
        self._refresh_history()
