from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from app.core.config import get_settings


class DocumentGenerator:
    def generate(self, task_id: str, payload: dict) -> dict[str, str]:
        settings = get_settings()
        report_dir = settings.runtime_dir / "reports" / task_id
        report_dir.mkdir(parents=True, exist_ok=True)

        json_path = report_dir / "result.json"
        md_path = report_dir / "result.md"

        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        md_path.write_text(self._to_markdown(payload), encoding="utf-8")
        return {"json": str(json_path.resolve()), "markdown": str(md_path.resolve())}

    def _to_markdown(self, payload: dict) -> str:
        lines = [
            f"# 线索报告 - {payload.get('task_id', '')}",
            "",
            f"- 生成时间: {datetime.utcnow().isoformat()}Z",
            f"- 目标App: {payload.get('target_app', '')}",
            f"- 关键词: {payload.get('keyword', '')}",
            f"- 搜索词: {payload.get('search_term', payload.get('keyword', ''))}",
            f"- 原始评论总数: {payload.get('lead_summary', {}).get('total_comments', 0)}",
            f"- 潜客总数: {len(payload.get('leads', []))}",
            f"- 目标潜客数: {payload.get('lead_summary', {}).get('target_leads', '')}",
            f"- 是否达标: {payload.get('lead_summary', {}).get('target_met', False)}",
            "",
            "## 潜客清单",
            "",
        ]
        assistant_message = payload.get("assistant_message", "")
        if assistant_message:
            lines.extend(["## AI结论", "", assistant_message, ""])
        leads = payload.get("leads", [])
        if not leads:
            lines.append("无潜客数据")
        for i, lead in enumerate(leads[:50], start=1):
            lines.append(
                f"{i}. **{lead.get('username','unknown')}** "
                f"[{lead.get('lead_level','low')}/{lead.get('lead_score',0)}]: {lead.get('content','')}"
            )
            reasons = lead.get("reasons", [])
            if reasons:
                lines.append(f"   - 命中原因: {', '.join(reasons)}")

        debug = payload.get("debug", {})
        samples = debug.get("raw_comment_samples", [])
        if samples:
            lines.extend(["", "## 调试抽样", "", f"仅展示 {len(samples)} 条原始评论样本，完整评论不再作为主结果输出。"])
            for i, c in enumerate(samples[:10], start=1):
                lines.append(f"{i}. **{c.get('username','')}**: {c.get('content','')}")
        return "\n".join(lines)


def read_file_content(path_str: str) -> tuple[str, bytes]:
    path = Path(path_str)
    return path.name, path.read_bytes()
