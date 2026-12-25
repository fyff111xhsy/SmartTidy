# SmartTidy（智能文件整理与批量归档助手）

现代软件设计课程项目 —— 基于 Python + `CustomTkinter` 的本地化智能文件整理桌面软件。

核心理念：**先扫描分析 → 再预览方案 → 安全执行 → 随时撤销（Undo）**。  
默认**离线可用**（`MOCK_MODE=true`），支持可选接入 DeepSeek API 生成语义化分类与重命名建议，断网或无 Key 时自动降级到本地规则引擎。

---

## 环境依赖

- 操作系统：Windows 10/11（代码路径使用 `pathlib`，兼容主流桌面平台）
- Python：3.10+
- 主要依赖：`customtkinter`、`openai`、`python-dotenv`、`pytest`、`ruff`、`pyinstaller`

## 快速启动

```powershell
# 1. 创建并激活虚拟环境
python -m venv .venv
.venv\Scripts\Activate.ps1

# 2. 安装依赖
pip install -r requirements.txt

# 3. 复制环境变量配置（默认 MOCK_MODE=true，无需 Key 即可运行）
Copy-Item .env.example .env

# 4. 生成一份安全的混乱演示目录（切勿用真实桌面做测试）
python scripts/generate_demo_files.py

# 5. 启动桌面软件
python app.py
```

## DeepSeek API 配置（可选）

编辑 `.env` 文件：

```ini
MOCK_MODE=false
AI_API_KEY=sk-你的DeepSeek密钥
AI_BASE_URL=https://api.deepseek.com
AI_MODEL=deepseek-chat
AI_TIMEOUT_SECONDS=15
```

> **隐私与成本说明**：仅发送文件名、扩展名、大小等元信息，**绝不读取或上传文件内容**。未配置 Key、超时或断网时自动降级到本地规则引擎。

## 目录结构

```text
SmartTidy/
├── app.py                     # 程序入口
├── requirements.txt           # Python 依赖
├── .env.example               # 配置模板
├── core/                      # 【成员 A 主责】纯业务逻辑（不依赖 UI）
│   ├── models.py              # 跨模块数据契约（dataclass）
│   ├── config.py              # 配置与默认分类规则
│   ├── scanner.py             # 扫描、统计与 SHA-256 重复检测
│   ├── rules.py               # 本地规则分类引擎
│   ├── ai_planner.py          # AI 建议封装（DeepSeek + Mock 降级）
│   ├── db.py                  # SQLite 历史批次与回滚日志
│   ├── executor.py            # 安全移动、冲突处理与一键撤销
│   └── reporter.py            # CSV / Markdown 报告导出
├── ui/                        # 【成员 B 主责】CustomTkinter 界面层
│   └── main_window.py         # 主窗口与侧边栏导航骨架
├── scripts/
│   └── generate_demo_files.py # 生成标准混乱演示文件夹
├── tests/                     # pytest 自动化测试
└── docs/                      # 课程全套文档模板
```

## 测试与代码检查

```powershell
pytest
ruff check .
```

## 打包为 EXE（Windows）

```powershell
pyinstaller --noconfirm --windowed --name SmartTidy app.py
```

打包产物位于 `dist/SmartTidy/`。
