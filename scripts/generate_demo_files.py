"""一键生成安全的演示用混乱文件夹（含重复文件、多种格式、同名冲突测试样例）。"""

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


if __name__ == "__main__":
    demo_path = generate_demo_workspace()
    print(f"已生成安全演示目录：{demo_path}")
    print("请在 SmartTidy 中选择该目录进行扫描、预览、执行与一键撤销测试。")
