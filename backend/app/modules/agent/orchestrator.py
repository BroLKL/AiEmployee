from __future__ import annotations

import time
from datetime import datetime
from typing import Protocol

from app.core.models import ActionType, TaskRecord, TaskStatus
from app.core.store import store
from app.modules.agent.decision_engine import DecisionEngine
from app.modules.docs.generator import DocumentGenerator
from app.modules.extract.comment_extractor import CommentExtractor
from app.modules.vision.parser import ScreenParser
from app.modules.web.xhs_web_workflow import XhsWebWorkflow


class DeviceControllerProtocol(Protocol):
    def screenshot(self, device_id: str) -> str:
        ...

    def tap(self, device_id: str, x: int, y: int) -> None:
        ...

    def input_text(self, device_id: str, text: str) -> None:
        ...

    def swipe(self, device_id: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        ...

    def start_app_template(self, device_id: str, target_app: str) -> None:
        ...


class AgentOrchestrator:
    def __init__(self, controller: DeviceControllerProtocol) -> None:
        self.controller = controller
        self.parser = ScreenParser()
        self.engine = DecisionEngine()
        self.extractor = CommentExtractor()
        self.docs = DocumentGenerator()

    def run_task(self, task: TaskRecord) -> None:
        store.update_task_status(task.id, TaskStatus.running)
        if self._is_windows_xhs_web_task(task):
            self._run_xhs_web_task(task)
            return
        self.controller.start_app_template(task.request.device_id, task.request.target_app)
        all_comments: list[dict] = []
        retry_budget = 2
        last_error = ""

        for step in range(task.request.max_steps):
            current_task = store.get_task(task.id)
            if not current_task:
                return
            if current_task.status == TaskStatus.paused:
                break

            try:
                screenshot_path = self.controller.screenshot(task.request.device_id)
                observation = self.parser.parse(screenshot_path)
                comments = self.extractor.extract(observation)
                all_comments.extend(comments)
                action = self.engine.decide(task, observation)
                self._apply_action(task.request.device_id, action)
                store.append_task_event(
                    task.id,
                    {
                        "ts": datetime.utcnow().isoformat() + "Z",
                        "step": step + 1,
                        "screenshot_path": screenshot_path,
                        "action": action.model_dump(),
                        "comments_found": len(comments),
                    },
                )
                time.sleep(1)
            except Exception as exc:
                last_error = str(exc)
                retry_budget -= 1
                store.append_task_event(
                    task.id,
                    {
                        "ts": datetime.utcnow().isoformat() + "Z",
                        "step": step + 1,
                        "error": last_error,
                        "retry_left": retry_budget,
                    },
                )
                if retry_budget < 0:
                    store.update_task_status(task.id, TaskStatus.failed)
                    return

        deduped = self.extractor.dedupe(all_comments)
        payload = {
            "task_id": task.id,
            "target_app": task.request.target_app,
            "keyword": task.request.keyword,
            "status": "done",
            "comments": deduped,
            "error": last_error,
        }
        report_paths = self.docs.generate(task.id, payload)
        store.update_task_result(task.id, payload, report_paths)
        if store.get_task(task.id) and store.get_task(task.id).status != TaskStatus.paused:
            store.update_task_status(task.id, TaskStatus.done)

    def _run_xhs_web_task(self, task: TaskRecord) -> None:
        last_error = ""
        comments: list[dict] = []
        leads: list[dict] = []
        try:
            workflow = XhsWebWorkflow()
            result = workflow.run(task)
            comments = result.get("comments", [])
            leads = result.get("leads", [])
        except Exception as exc:
            last_error = str(exc)
            store.append_task_event(
                task.id,
                {
                    "ts": datetime.utcnow().isoformat() + "Z",
                    "type": "error",
                    "message": last_error,
                },
            )
            store.update_task_status(task.id, TaskStatus.failed)
            return

        payload = {
            "task_id": task.id,
            "target_app": task.request.target_app,
            "keyword": task.request.keyword,
            "search_term": task.request.search_term,
            "status": "done",
            "leads": leads,
            "assistant_message": result.get("assistant_message", ""),
            "lead_summary": {
                "total_comments": len(comments),
                "total_leads": len(leads),
                "high_intent_leads": len([x for x in leads if x.get("lead_level") == "high"]),
                "target_leads": task.request.target_leads,
                "target_met": len(leads) >= task.request.target_leads,
            },
            # 原始评论仅保留为调试证据，不再作为主结果输出
            "debug": {
                "raw_comment_count": len(comments),
                "raw_comment_samples": comments[:20],
            },
            "error": last_error,
        }
        report_paths = self.docs.generate(task.id, payload)
        store.update_task_result(task.id, payload, report_paths)
        store.update_task_status(task.id, TaskStatus.done)

    def _is_windows_xhs_web_task(self, task: TaskRecord) -> bool:
        controller_name = type(self.controller).__name__.lower()
        target_app = (task.request.target_app or "").lower()
        return "windowscontroller" in controller_name and target_app in {"xiaohongshu_web", "xhs_web", "xiaohongshu"}

    def _apply_action(self, device_id: str, action) -> None:
        if action.action == ActionType.tap and action.x is not None and action.y is not None:
            self.controller.tap(device_id, action.x, action.y)
            return
        if action.action == ActionType.input and action.text is not None:
            self.controller.input_text(device_id, action.text)
            return
        if action.action == ActionType.swipe:
            self.controller.swipe(
                device_id,
                action.x or 500,
                action.y or 1400,
                action.x2 or 500,
                action.y2 or 600,
                action.duration_ms,
            )
            return
