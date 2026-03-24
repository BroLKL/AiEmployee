from __future__ import annotations

from app.core.models import AgentAction, ActionType, ScreenObservation, TaskRecord
from app.modules.agent.providers import build_provider


class DecisionEngine:
    def decide(self, task: TaskRecord, observation: ScreenObservation) -> AgentAction:
        provider = build_provider(task.request.llm_provider)
        prompt = self._build_prompt(task, observation)
        result = provider.decide(prompt)
        action_name = str(result.get("action", "wait")).lower()
        action = ActionType(action_name) if action_name in ActionType._value2member_map_ else ActionType.wait
        return AgentAction(
            action=action,
            reason=str(result.get("reason", "")),
            x=self._safe_int(result.get("x")),
            y=self._safe_int(result.get("y")),
            x2=self._safe_int(result.get("x2")),
            y2=self._safe_int(result.get("y2")),
            text=result.get("text"),
        )

    def _build_prompt(self, task: TaskRecord, observation: ScreenObservation) -> str:
        elements = [
            {
                "text": e.text,
                "center": [(e.x1 + e.x2) // 2, (e.y1 + e.y2) // 2],
                "clickable": e.clickable,
            }
            for e in observation.elements[:10]
        ]
        return (
            "目标: 在评论区抓取销售线索。\n"
            f"关键词: {task.request.keyword}\n"
            f"当前OCR: {observation.ocr_lines[:20]}\n"
            f"可操作元素: {elements}\n"
            "请输出JSON: {action,tap坐标x/y,滑动x/y/x2/y2,text,reason}。"
        )

    @staticmethod
    def _safe_int(value: object) -> int | None:
        try:
            return int(value) if value is not None else None
        except Exception:
            return None
