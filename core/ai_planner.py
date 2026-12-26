"""AI 智能分类增强模块（兼容 DeepSeek / OpenAI SDK，支持离线 Mock 降级）。

文件作用：
- 当 `MOCK_MODE=false` 且配置了有效 `AI_API_KEY` 时，调用大模型对文件名进行语义化一级分类优化。
- 隐私保护边界：仅发送文件名、扩展名与当前分类等元信息，绝不读取或上传任何文件内容。
- 稳定性保障：任意网络异常、超时、JSON 解析失败都会自动捕获并降级为本地规则方案，确保主流程不中断。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from core.config import AppConfig
from core.models import PlanItem


@dataclass(slots=True)
class AIEnhanceResult:
    """AI 增强执行结果及提示信息。"""

    plans: list[PlanItem]
    used_ai: bool
    notice: str
    estimated_tokens: int = 0


def enhance_plan_with_ai(
    plans: list[PlanItem],
    config: AppConfig,
    root_dir: Path | None = None,
) -> AIEnhanceResult:
    """对整理方案进行可选 AI 语义分类优化。

    仅发送文件名、扩展名和大小等元信息，绝不读取文件内容。
    当 MOCK_MODE=true、未配置 Key 或调用失败时，自动降级为本地规则结果。
    """
    if not plans:
        return AIEnhanceResult(plans=plans, used_ai=False, notice="没有需要优化的文件。")

    if config.mock_mode:
        return AIEnhanceResult(
            plans=plans,
            used_ai=False,
            notice="当前为离线 Mock 模式，已使用本地规则引擎生成方案。",
        )

    if not config.has_valid_ai_key:
        return AIEnhanceResult(
            plans=plans,
            used_ai=False,
            notice="未检测到有效的 AI_API_KEY，已自动降级为本地规则引擎。",
        )

    try:
        from openai import OpenAI

        client = OpenAI(
            api_key=config.ai_api_key,
            base_url=config.ai_base_url,
            timeout=config.ai_timeout_seconds,
        )

        # 仅发送待移动文件的元信息（跳过重复隔离项）
        candidates = [
            {"index": i, "name": p.source_path.name, "current_category": p.category}
            for i, p in enumerate(plans)
            if p.action == "move"
        ]
        if not candidates:
            return AIEnhanceResult(plans=plans, used_ai=False, notice="无普通移动项需 AI 分类。")

        prompt = (
            "你是文件整理助手。请根据以下文件名列表，将文件归入更清晰的中文一级分类"
            "（如：课程作业、学习资料、财务凭证、截图与图片、软件安装包、压缩归档、代码项目、其他）。"
            "只返回 JSON 数组，每项格式为 {\"index\": int, \"category\": str, \"reason\": str}，不要输出多余文字。\n"
            f"文件列表：{json.dumps(candidates, ensure_ascii=False)}"
        )

        response = client.chat.completions.create(
            model=config.ai_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )
        content = (response.choices[0].message.content or "").strip()
        suggestions = json.loads(content)
        total_tokens = getattr(getattr(response, "usage", None), "total_tokens", 0) or 0

        for item in suggestions:
            idx = item.get("index")
            new_cat = str(item.get("category", "")).strip()
            reason = str(item.get("reason", "AI 语义分类建议")).strip()
            if isinstance(idx, int) and 0 <= idx < len(plans) and new_cat:
                plan = plans[idx]
                if plan.action == "move":
                    base_dir = root_dir if root_dir is not None else plan.target_path.parent.parent
                    plan.category = new_cat
                    plan.target_path = base_dir / new_cat / plan.source_path.name
                    plan.source = "ai"
                    plan.reason = f"AI 建议：{reason}"

        return AIEnhanceResult(
            plans=plans,
            used_ai=True,
            notice=f"已完成 DeepSeek 智能分类优化（约消耗 {total_tokens} tokens）。",
            estimated_tokens=total_tokens,
        )
    except Exception as exc:  # noqa: BLE001 - 课程要求：外部 API 失败时优雅降级
        for plan in plans:
            if plan.source == "rule":
                plan.source = "mock_fallback"
        return AIEnhanceResult(
            plans=plans,
            used_ai=False,
            notice=f"AI 调用失败，已自动降级为本地规则（原因：{exc}）。",
        )
