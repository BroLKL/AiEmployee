from __future__ import annotations

import json
import re
from datetime import datetime
from threading import Thread
from uuid import uuid4

from openai import OpenAI

from app.core.config import get_settings
from app.core.models import (
    AgentSessionMessage,
    AgentSessionRecord,
    AgentSessionStatus,
    CreateTaskRequest,
    DevicePlatform,
    TaskRecord,
)
from app.core.store import store
from app.modules.agent.context_manager import ContextManager
from app.modules.agent.orchestrator import AgentOrchestrator
from app.modules.agent.persistent_memory import PersistentMemory
from app.modules.agent.protocol import SubagentProtocol
from app.modules.agent.skill_registry import SkillRegistry
from app.modules.agent.skills import build_chat_agent_skills
from app.modules.agent.session_summarizer import SessionSummarizer
from app.modules.agent.task_intent import parse_task_intent
from app.modules.agent.trace import TraceLogger
from app.modules.agent.tool_installer import ToolInstaller
from app.modules.agent.tool_registry import ToolRegistry
from app.modules.agent.tools import build_chat_agent_tools
from app.modules.device.adb_controller import AdbController, MockAndroidController
from app.modules.device.windows_controller import WindowsController
from app.modules.ops.xhs_ops_agent import XhsOpsAgent


class ChatAgentService:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.ops_agent = XhsOpsAgent()
        self.memory = PersistentMemory()
        self.installer = ToolInstaller()
        self.session_summarizer = SessionSummarizer()
        self.context_manager = ContextManager(self.memory, self.session_summarizer)
        self.protocol = SubagentProtocol()
        self.trace_logger = TraceLogger()
        self.skill_registry = SkillRegistry()
        self.tool_registry = ToolRegistry()
        self._register_skills()
        self._register_tools()

    def start_session_run(self, session_id: str) -> None:
        thread = Thread(target=self.run_session, args=(session_id,), daemon=True)
        thread.start()

    def run_session(self, session_id: str) -> None:
        session = store.get_session(session_id)
        if not session:
            return
        store.update_session_status(session_id, AgentSessionStatus.running)
        store.append_session_trace(
            session_id,
            self.trace_logger.event(
                kind="session_run_started",
                message="开始执行新一轮 Agent loop。",
                data={"session_id": session_id},
            ),
        )
        try:
            for _ in range(6):
                session = store.get_session(session_id)
                if not session:
                    return
                decision = self._decide_next_action(session)
                thought = str(decision.get("thought", "")).strip()
                if thought:
                    store.append_session_message(
                        session_id,
                        AgentSessionMessage(
                            id=str(uuid4()),
                            role="assistant",
                            content=thought,
                            kind="thought",
                        ),
                    )

                action = str(decision.get("action", "finish"))
                skill_id = str(decision.get("skill", "")).strip()
                arguments = decision.get("arguments", {}) if isinstance(decision.get("arguments"), dict) else {}
                store.append_session_trace(
                    session_id,
                    self.trace_logger.event(
                        kind="decision_made",
                        message=thought or f"选择动作 {action}",
                        skill_id=skill_id,
                        tool_id=action if action != "finish" else "",
                        data={"arguments": arguments},
                    ),
                )
                if action == "finish":
                    response = str(decision.get("response", "任务已处理完成。")).strip() or "任务已处理完成。"
                    final_result = decision.get("final_result", {})
                    final_result = final_result if isinstance(final_result, dict) else {}
                    session_summary = self._build_session_summary(session, response, final_result)
                    memory_updates = self._record_session_memory(session, session_summary, final_result)
                    enriched_result = dict(final_result)
                    enriched_result.setdefault("session_summary", session_summary)
                    if memory_updates:
                        enriched_result.setdefault("memory_updates", memory_updates)
                    store.append_session_message(
                        session_id,
                        AgentSessionMessage(
                            id=str(uuid4()),
                            role="assistant",
                            content=response,
                            kind="final",
                            meta={"result": enriched_result},
                        ),
                    )
                    store.update_session_result(session_id, enriched_result)
                    artifacts = self._extract_artifacts(session, skill_id, enriched_result, session_summary, memory_updates)
                    store.update_session_artifacts(session_id, artifacts)
                    store.update_session_memory(session_id, memory_updates, session_summary)
                    store.append_session_trace(
                        session_id,
                        self.trace_logger.event(
                            kind="session_finished",
                            message=response,
                            skill_id=skill_id,
                            data={
                                "session_summary": session_summary,
                                "memory_update_count": len(memory_updates),
                                "handoff_ready": bool(artifacts.get("handoff")),
                            },
                        ),
                    )
                    store.update_session_status(session_id, AgentSessionStatus.done)
                    return

                tool_result = self._execute_tool(session, action, arguments, skill_id=skill_id)
                store.append_session_tool_call(
                    session_id,
                    {
                        "ts": datetime.utcnow().isoformat() + "Z",
                        "skill": skill_id,
                        "tool": action,
                        "arguments": arguments,
                        "result_preview": self._preview_tool_result(tool_result),
                    },
                )
                store.append_session_trace(
                    session_id,
                    self.trace_logger.event(
                        kind="tool_executed",
                        message=f"执行工具 {action}",
                        skill_id=skill_id,
                        tool_id=action,
                        data={"result_preview": self._preview_tool_result(tool_result)},
                    ),
                )
                store.append_session_message(
                    session_id,
                    AgentSessionMessage(
                        id=str(uuid4()),
                        role="tool",
                        content=json.dumps(tool_result, ensure_ascii=False),
                        kind="tool_result",
                        meta={"tool": action},
                    ),
                )
            store.append_session_message(
                session_id,
                AgentSessionMessage(
                    id=str(uuid4()),
                    role="assistant",
                    content="本轮达到最大思考步数，我先停在这里。你可以继续补充要求，我会接着处理。",
                    kind="final",
                ),
            )
            store.update_session_status(session_id, AgentSessionStatus.waiting)
        except Exception as exc:
            store.append_session_trace(
                session_id,
                self.trace_logger.event(
                    kind="session_failed",
                    message=str(exc),
                    data={"session_id": session_id},
                ),
            )
            store.append_session_message(
                session_id,
                AgentSessionMessage(
                    id=str(uuid4()),
                    role="assistant",
                    content=f"Agent 执行失败：{exc}",
                    kind="error",
                ),
            )
            store.update_session_status(session_id, AgentSessionStatus.failed)

    def _decide_next_action(self, session: AgentSessionRecord) -> dict:
        provider = (session.llm_provider or "").lower()
        api_key = ""
        base_url = ""
        model = ""
        if provider == "openai" and self.settings.openai_api_key:
            api_key = self.settings.openai_api_key
            base_url = self.settings.openai_base_url
            model = self.settings.openai_model
        elif provider == "deepseek" and self.settings.deepseek_api_key:
            api_key = self.settings.deepseek_api_key
            base_url = self.settings.deepseek_base_url
            model = self.settings.deepseek_model

        if not api_key:
            return self._rule_based_decision(session)

        context_payload = self.context_manager.build(session)
        if context_payload["session_summary"] and context_payload["session_summary"] != session.session_summary:
            store.update_session_memory(session.id, session.memory_updates, context_payload["session_summary"])
        conversation = context_payload["recent_messages"]
        memory_summary = context_payload["memory_context"]
        selected_skill = self.skill_registry.select_skill(session)
        allowed_tool_ids = selected_skill.tool_ids if selected_skill else None
        action_prompt = self.tool_registry.render_prompt(agent_type="chat", tool_ids=allowed_tool_ids)
        skill_prompt = self.skill_registry.render_prompt()
        prompt = (
            "你是聊天式 AI Agent。你需要根据对话历史持续决定下一步调用什么工具。\n"
            "先判断当前最适合的 skill，再在 skill 允许的工具中选择 action。\n"
            "可用 skill:\n"
            f"{skill_prompt}\n"
            "可用 action:\n"
            f"{action_prompt}\n"
            "7. finish: 当已经拿到足够结果时，直接回复用户\n"
            "只输出 JSON，格式:\n"
            '{"thought":"简短思考","skill":"skill名","action":"工具名或finish","arguments":{},"response":"给用户的话","final_result":{}}\n'
            "规则:\n"
            "- 如果用户要找客户/潜客/买家，优先 parse_lead_intent，再 collect_xhs_leads，再 finish\n"
            "- 如果用户要运营账号/写笔记/做视频/做宣传，优先 generate_ops_plan，再 finish\n"
            "- 如果用户表达了长期偏好、运营习惯、店铺信息，可调用 write_memory 记住\n"
            "- 如果缺少依赖/浏览器/包，可调用 install_tool\n"
            "- write_memory 时尽量提供 category，可选: user_profile/shop_profile/preferences/long_term_notes/experience_notes\n"
            "- 如果 tool 已经返回足够结果，就 finish\n"
            f"当前推断 skill: {selected_skill.id if selected_skill else 'none'}\n"
            f"当前状态: {json.dumps(context_payload['active_task_state'], ensure_ascii=False)}\n"
            f"会话摘要: {context_payload['session_summary']}\n"
            f"相关长期记忆: {json.dumps(memory_summary, ensure_ascii=False)}\n"
            f"最近工具结果: {json.dumps(context_payload['recent_tool_calls'], ensure_ascii=False)}\n"
            f"最近对话: {json.dumps(conversation, ensure_ascii=False)}"
        )
        client = OpenAI(api_key=api_key, base_url=base_url)
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "你是工具调用 Agent，只输出 JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
        content = resp.choices[0].message.content or "{}"
        decision = json.loads(self._extract_json(content))
        if selected_skill and not str(decision.get("skill", "")).strip():
            decision["skill"] = selected_skill.id
        return decision

    def _rule_based_decision(self, session: AgentSessionRecord) -> dict:
        user_messages = [m.content for m in session.messages if m.role == "user"]
        last_user = user_messages[-1] if user_messages else ""
        tool_messages = [m for m in session.messages if m.kind == "tool_result"]
        if not tool_messages:
            if any(word in last_user for word in ["记住", "长期", "以后都", "偏好", "习惯", "店铺名", "商家名"]):
                return {
                    "thought": "用户希望保留长期信息，先写入长期记忆。",
                    "skill": "memory_management",
                    "action": "write_memory",
                    "arguments": self._infer_memory_arguments(last_user),
                }
            if any(word in last_user for word in ["安装", "下载", "依赖", "工具", "浏览器"]):
                return {
                    "thought": "用户提到安装或下载工具，先读取记忆再执行安装。",
                    "skill": "tool_setup",
                    "action": "read_memory",
                    "arguments": {},
                }
            if any(word in last_user for word in ["运营", "笔记", "视频", "宣传", "发布"]):
                return {
                    "thought": "先生成运营方案，再继续细化。",
                    "skill": "marketing_ops",
                    "action": "generate_ops_plan",
                    "arguments": {"message": last_user},
                }
            return {
                "thought": "先解析用户的线索挖掘意图。",
                "skill": "lead_generation",
                "action": "parse_lead_intent",
                "arguments": {"message": last_user},
            }
        last_tool = tool_messages[-1]
        last_tool_name = str(last_tool.meta.get("tool", ""))
        parsed = json.loads(last_tool.content)
        if last_tool_name == "parse_lead_intent":
            return {
                "thought": "意图已明确，开始调用采集工具。",
                "skill": "lead_generation",
                "action": "collect_xhs_leads",
                "arguments": parsed,
            }
        if last_tool_name == "read_memory":
            if any(word in last_user for word in ["安装", "下载", "依赖", "工具", "浏览器"]):
                return {
                    "thought": "开始执行工具安装。",
                    "skill": "tool_setup",
                    "action": "install_tool",
                    "arguments": self._infer_install_arguments(last_user),
                }
            return {
                "thought": "长期记忆已读取，可以结束并反馈。",
                "skill": "memory_management",
                "action": "finish",
                "response": "我已经读取了长期记忆文件，后续会按这些长期信息继续执行。",
                "final_result": parsed if isinstance(parsed, dict) else {},
            }
        if last_tool_name == "write_memory":
            return {
                "thought": "长期记忆已写入，给用户一个确认。",
                "skill": "memory_management",
                "action": "finish",
                "response": "我已经把这条长期信息记住了，后续会在新的会话里继续沿用。",
                "final_result": parsed if isinstance(parsed, dict) else {},
            }
        if last_tool_name == "install_tool":
            return {
                "thought": "安装动作已执行，反馈结果并写入长期记忆。",
                "skill": "tool_setup",
                "action": "finish",
                "response": "工具安装动作已经执行完成，我也会把结果写入长期记忆文件，方便后续复用。",
                "final_result": parsed if isinstance(parsed, dict) else {},
            }
        if last_tool_name in {"collect_xhs_leads", "generate_ops_plan"}:
            result = parsed if isinstance(parsed, dict) else {}
            if last_tool_name == "collect_xhs_leads":
                leads = result.get("leads", [])
                answer = result.get("assistant_message", "")
                return {
                    "thought": "采集结果已返回，整理成最终答复。",
                    "skill": "lead_generation",
                    "action": "finish",
                    "response": answer or f"已为你筛出 {len(leads)} 位潜在客户。",
                    "final_result": result,
                }
            return {
                "thought": "运营方案已生成，整理给用户。",
                "skill": "marketing_ops",
                "action": "finish",
                "response": "我已经根据你的商品信息生成了一套运营方案、素材提示词和笔记草稿。",
                "final_result": result,
            }
        return {"thought": "当前信息已足够，直接结束。", "skill": "", "action": "finish", "response": "本轮已处理完成。", "final_result": {}}

    def _execute_tool(self, session: AgentSessionRecord, action: str, arguments: dict, *, skill_id: str = "") -> dict:
        if skill_id:
            skill = self.skill_registry.get(skill_id)
            if skill and action not in skill.tool_ids:
                return {"error": f"skill {skill_id} 不允许调用工具 {action}"}
        return self.tool_registry.execute(
            action,
            arguments,
            agent_type="chat",
            context={"session": session},
        )

    def _register_skills(self) -> None:
        for skill in build_chat_agent_skills():
            self.skill_registry.register(skill)

    def _register_tools(self) -> None:
        handlers = {
            "parse_lead_intent": self._run_parse_lead_intent,
            "collect_xhs_leads": self._run_collect_xhs_leads,
            "read_memory": self._run_read_memory,
            "write_memory": self._run_write_memory,
            "install_tool": self._run_install_tool,
            "generate_ops_plan": self._run_generate_ops_plan,
        }
        for tool in build_chat_agent_tools(handlers):
            self.tool_registry.register(tool)

    def _run_parse_lead_intent(self, arguments: dict, context: dict) -> dict:
        session = context["session"]
        message = str(arguments.get("message") or self._last_user_message(session))
        return parse_task_intent(message, session.llm_provider)

    def _run_collect_xhs_leads(self, arguments: dict, context: dict) -> dict:
        session = context["session"]
        return self._tool_collect_xhs_leads(session, arguments)

    def _run_read_memory(self, arguments: dict, context: dict) -> dict:
        session = context["session"]
        query = str(arguments.get("query") or self._last_user_message(session))
        return self.memory.recall(query=query, target_app=session.target_app)

    def _run_write_memory(self, arguments: dict, context: dict) -> dict:
        session = context["session"]
        return self._tool_write_memory(session, arguments)

    def _run_install_tool(self, arguments: dict, context: dict) -> dict:
        manager = str(arguments.get("manager", "pip"))
        package_name = str(arguments.get("package_name", ""))
        result = self.installer.install(manager=manager, package_name=package_name)
        self.memory.record_tool_install(tool_name=package_name, manager=manager, result=result)
        return result

    def _run_generate_ops_plan(self, arguments: dict, context: dict) -> dict:
        session = context["session"]
        message = str(arguments.get("message") or self._last_user_message(session))
        return self.ops_agent.build_preview(
            message=message,
            llm_provider=session.llm_provider,
            product_name=str(arguments.get("product_name", "")),
            product_info=str(arguments.get("product_info", "")),
            shop_name=str(arguments.get("shop_name", "")),
            target_platform="xiaohongshu",
        )

    def _tool_collect_xhs_leads(self, session: AgentSessionRecord, arguments: dict) -> dict:
        device = store.get_device(session.device_id)
        if not device:
            return {"error": "设备未绑定"}
        task_req = CreateTaskRequest(
            device_id=session.device_id,
            target_app=str(arguments.get("app_hint", session.target_app or "xiaohongshu_web")),
            keyword=str(arguments.get("keyword", "销售线索")),
            search_term=str(arguments.get("search_term", arguments.get("keyword", "销售线索"))),
            execution_mode=session.execution_mode,
            llm_provider=session.llm_provider,
            max_steps=20,
            require_contact=bool(arguments.get("require_contact", False)),
            exclude_ads=True,
            customer_intent_required=True,
            target_leads=int(arguments.get("target_leads", 3)),
        )
        task = TaskRecord(id=str(uuid4()), request=task_req)
        store.create_task(task)
        controller = self._get_controller(device.platform, device.is_mock or session.execution_mode == "mock")
        orchestrator = AgentOrchestrator(controller)
        orchestrator.run_task(task)
        result_task = store.get_task(task.id)
        result = result_task.result if result_task else {}
        return {
            "task_id": task.id,
            "keyword": result.get("keyword", task_req.keyword),
            "search_term": result.get("search_term", task_req.search_term),
            "leads": result.get("leads", []),
            "lead_summary": result.get("lead_summary", {}),
            "assistant_message": result.get("assistant_message", ""),
            "report_paths": result_task.report_paths if result_task else {},
            "error": result.get("error", ""),
        }

    def _tool_write_memory(self, session: AgentSessionRecord, arguments: dict) -> dict:
        content = str(arguments.get("content") or self._last_user_message(session)).strip()
        tags = list(arguments.get("tags", [])) if isinstance(arguments.get("tags", []), list) else []
        category = str(arguments.get("category", "")).strip()
        key = str(arguments.get("key", "")).strip()
        value = arguments.get("value")
        result = self.memory.remember(
            category=category,
            content=content,
            key=key,
            value=value,
            tags=tags,
            source="agent_session",
        )
        result["memory_path"] = str(self.memory.path)
        return result

    @staticmethod
    def _last_user_message(session: AgentSessionRecord) -> str:
        for message in reversed(session.messages):
            if message.role == "user":
                return message.content
        return ""

    @staticmethod
    def _preview_tool_result(payload: dict) -> dict:
        if "leads" in payload:
            return {
                "lead_count": len(payload.get("leads", [])),
                "assistant_message": payload.get("assistant_message", ""),
            }
        if "note_drafts" in payload:
            return {
                "product_name": payload.get("product_name", ""),
                "draft_count": len(payload.get("note_drafts", [])),
            }
        if "relevant_notes" in payload or "relevant_episodes" in payload:
            return {
                "memory_path": payload.get("path", ""),
                "notes_count": len(payload.get("relevant_notes", [])),
                "episode_count": len(payload.get("relevant_episodes", [])),
                "installed_tools_count": len(payload.get("installed_tools", [])),
            }
        if "profile_update" in payload:
            return {
                "status": payload.get("status", ""),
                "profile_update": payload.get("profile_update", {}),
            }
        if "tool_name" in payload or "manager" in payload:
            return {
                "status": payload.get("status", ""),
                "manager": payload.get("manager", ""),
                "tool_name": payload.get("tool_name", ""),
                "verified": payload.get("verified", False),
            }
        return payload

    def _build_session_summary(self, session: AgentSessionRecord, response: str, final_result: dict) -> str:
        last_user = self._last_user_message(session)
        if final_result.get("leads"):
            return f"用户任务：{last_user}；本轮完成了线索采集，筛出 {len(final_result.get('leads', []))} 位潜在客户。"
        if final_result.get("content_strategy") or final_result.get("note_drafts"):
            return f"用户任务：{last_user}；本轮完成了运营方案生成，并返回了策略和草稿。"
        if final_result.get("profile_update") or final_result.get("note"):
            return f"用户任务：{last_user}；本轮将长期信息写入记忆。"
        return f"用户任务：{last_user or '未提供'}；Agent 回复：{response}"

    def _record_session_memory(self, session: AgentSessionRecord, session_summary: str, final_result: dict) -> list[dict]:
        last_user = self._last_user_message(session)
        if not last_user and not session_summary:
            return []
        tags = ["agent_session", session.target_app]
        if final_result.get("leads"):
            tags.append("lead_collection")
        if final_result.get("content_strategy") or final_result.get("note_drafts"):
            tags.append("ops_plan")
        episode = self.memory.add_episode_summary(
            session_summary,
            goal=last_user,
            tags=tags,
        )
        return [{"type": "episode_summary", "episode": episode}]

    def _extract_artifacts(
        self,
        session: AgentSessionRecord,
        skill_id: str,
        final_result: dict,
        session_summary: str,
        memory_updates: list[dict],
    ) -> dict:
        artifacts: dict[str, dict] = {}
        if isinstance(final_result.get("report_paths"), dict):
            artifacts["report_paths"] = final_result["report_paths"]
        skill = self.skill_registry.get(skill_id) if skill_id else None
        handoff = self.protocol.build_handoff_envelope(
            session,
            agent_type=skill_id or "general_chat",
            goal=self._last_user_message(session),
            allowed_tools=list(skill.tool_ids) if skill else [],
            memory_hints=self.memory.recall(query=self._last_user_message(session), target_app=session.target_app),
            summary=session_summary,
            result=final_result,
            memory_updates=memory_updates,
            artifacts=artifacts.copy(),
            handoff_ready=bool(final_result),
        )
        artifacts["handoff"] = handoff.model_dump()
        return artifacts

    @staticmethod
    def _extract_json(content: str) -> str:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end == -1:
            return "{}"
        return content[start : end + 1]

    @staticmethod
    def _get_controller(platform: DevicePlatform, use_mock: bool):
        if platform == DevicePlatform.windows:
            if use_mock:
                return MockAndroidController()
            return WindowsController()
        if use_mock:
            return MockAndroidController()
        return AdbController()

    @staticmethod
    def _infer_install_arguments(text: str) -> dict:
        lowered = (text or "").lower()
        if "playwright" in lowered or "chromium" in lowered or "firefox" in lowered or "webkit" in lowered:
            browser = "chromium"
            for item in ["chromium", "firefox", "webkit"]:
                if item in lowered:
                    browser = item
                    break
            return {"manager": "playwright", "package_name": browser}
        if "npm" in lowered:
            match = next((part for part in re.split(r"\s+", text) if re.fullmatch(r"[@A-Za-z0-9/_\.\-]+", part) and part.lower() not in {"npm", "install", "安装"}), "")
            return {"manager": "npm", "package_name": match or "playwright"}
        match = next((part for part in re.split(r"\s+", text) if re.fullmatch(r"[A-Za-z0-9._\-\[\]]+", part) and part.lower() not in {"pip", "install", "安装"}), "")
        return {"manager": "pip", "package_name": match or "httpx"}

    @staticmethod
    def _infer_memory_arguments(text: str) -> dict:
        content = (text or "").strip()
        if any(word in content for word in ["店铺名", "商家名", "主营", "主卖", "卖的是", "我们卖"]):
            return {
                "category": "shop_profile",
                "key": "business_context",
                "value": content,
                "content": content,
                "tags": ["shop_profile"],
            }
        if any(word in content for word in ["偏好", "以后", "优先", "习惯", "记住"]):
            return {
                "category": "preferences",
                "key": "working_preference",
                "value": content,
                "content": content,
                "tags": ["preference"],
            }
        return {
            "category": "long_term_notes",
            "content": content,
            "tags": ["long_term_note"],
        }
