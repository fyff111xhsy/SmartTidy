"""演示数据集一键生成脚本。

文件作用：
- 生成 `demo_workspace/`：包含多格式文件、内容相同的重复文件、大小相同内容不同的对照文件、无后缀文件及嵌套子目录。
- 生成 `demo_library/`：模拟用户已经分类好的“图书馆”目录（课程资料、生活照片、软件备份），用于体验图书馆归档模式。
- 提示：开发测试全程请使用本脚本生成的临时目录，切勿直接操作个人桌面。
"""

from __future__ import annotations

import shutil
from pathlib import Path


def generate_demo_workspace(base_dir: Path | None = None) -> Path:
    target = base_dir or (Path(__file__).resolve().parent.parent / "demo_workspace")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)

    # 多种格式样本文件
    files: dict[str, bytes] = {
        "现代软件设计_期末复习重点.pdf": b"%PDF-1.4 demo course notes content A",
        "2026年12月实验报告草稿.docx": b"DOCX demo lab report content",
        "课程成绩统计表.xlsx": b"XLSX demo grades",
        "读书笔记.md": "# 现代软件设计读书笔记\n\n模块化与可回滚设计很重要。\n".encode(),
        "桌面截图_20261220.png": b"\x89PNG\r\n\x1a\ndemo image bytes",
        "校园风景.jpg": b"\xff\xd8\xffdemo jpeg bytes",
        "课堂录音片段.mp3": b"ID3demo audio",
        "项目资料备份.zip": b"PK\x03\x04demo zip",
        "python_tool_setup.exe": b"MZdemo installer",
        "data_clean.py": b"print('hello smarttidy')\n",
        "config_backup.json": b'{"mode": "demo"}\n',
        "无后缀备忘": b"plain note without extension",
        # 重复文件内容完全相同但文件名不同
        "现代软件设计_期末复习重点_副本.pdf": b"%PDF-1.4 demo course notes content A",
        "桌面截图_重复拷贝.png": b"\x89PNG\r\n\x1a\ndemo image bytes",
        # 大小相同但内容不同（用于验证不误判重复）
        "same_size_A.txt": b"1234567890",
        "same_size_B.txt": b"abcdefghij",
    }

    for rel_name, content in files.items():
        (target / rel_name).write_bytes(content)

    # 嵌套子目录样本
    sub = target / "临时下载"
    sub.mkdir()
    (sub / "参考文献1.pdf").write_bytes(b"%PDF-1.4 paper reference")
    (sub / "演讲PPT终稿.pptx").write_bytes(b"PPTX demo slides")

    return target


def generate_demo_library(base_dir: Path | None = None) -> Path:
    """生成模拟的现有“图书馆”目标目录（含已分类文件夹和既有文件）。"""
    lib = base_dir or (Path(__file__).resolve().parent.parent / "demo_library")
    if lib.exists():
        shutil.rmtree(lib)
    (lib / "课程资料").mkdir(parents=True, exist_ok=True)
    (lib / "课程资料" / "数据结构讲义.pdf").write_bytes(b"%PDF-1.4 existing course pdf")
    (lib / "课程资料" / "操作系统复习.docx").write_bytes(b"DOCX existing review")
    (lib / "生活照片").mkdir(parents=True, exist_ok=True)
    (lib / "生活照片" / "毕业合照.jpg").write_bytes(b"\xff\xd8\xffexisting photo")
    (lib / "生活照片" / "宿舍日常.png").write_bytes(b"\x89PNG\r\n\x1a\nexisting png")
    (lib / "软件备份").mkdir(parents=True, exist_ok=True)
    (lib / "软件备份" / "历史存档.zip").write_bytes(b"PK\x03\x04existing zip")
    return lib


if __name__ == "__main__":
    demo_path = generate_demo_workspace()
    lib_path = generate_demo_library()
    print(f"已生成安全演示目录：{demo_path}")
    print(f"已生成模拟图书馆目录：{lib_path}")
    print("请在 SmartTidy 中选择 demo_workspace 扫描，并在“预览与执行”页尝试将 demo_library 设为目标目录（开启图书馆模式）。")
