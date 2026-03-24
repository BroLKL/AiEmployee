from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from uuid import uuid4

from app.core.models import MarketingAgentTurnResponse, MarketingBrief, MarketingResponseStatus, MarketingSessionRecord, MarketingState
from app.core.store import store
from app.modules.agent.persistent_memory import PersistentMemory
from app.modules.ops.marketing_session_store import MarketingSessionStore
from app.modules.ops.xhs_ops_agent import XhsOpsAgent


_CONFIRM_PATTERNS = re.compile(r"(确认|好的|对的|可以|行|ok|yes|继续|生成方案|开始生成|没问题|就这样)", re.IGNORECASE)
_CONTINUE_PATTERNS = re.compile(r"(继续|生成草稿|生成正文|出草稿|继续生成|draft|continue)", re.IGNORECASE)
_REVISE_HINTS = ("改", "重写", "调整", "优化", "换一版", "不要", "太", "修改", "偏", "不够")
_SAVE_MEMORY_HINTS = ("保存记忆", "写入记忆", "归档", "结束任务", "任务完成")


class MarketingOpsAgentService:
    """小红书营销运营 Agent V2：会话可恢复、状态机可追踪、结果可封装。"""

    def __init__(self) -> None:
        self.ops = XhsOpsAgent()
        self.memory = PersistentMemory()
        self.session_store = MarketingSessionStore()

    def create_session(self, llm_provider: str = "deepseek") -> MarketingSessionRecord:
        session = MarketingSessionRecord(id=str(uuid4()), llm_provider=llm_provider)
        return self._persist_session(session, create=True)

    def list_sessions(self) -> list[MarketingSessionRecord]:
        sessions = self.session_store.list()
        for session in sessions:
            store.create_marketing_session(session)
        return sessions

    def get_session(self, session_id: str) -> MarketingSessionRecord | None:
        session = store.get_marketing_session(session_id)
        if session:
            return session
        session = self.session_store.load(session_id)
        if session:
            store.create_marketing_session(session)
        return session

    def turn(
        self,
        session_id: str | None,
        message: str,
        brief_overrides: dict[str, Any],
        llm_provider: str,
    ) -> MarketingAgentTurnResponse:
        session = self.get_session(session_id) if session_id else None
        if not session:
            session = self.create_session(llm_provider=llm_provider)

        provider = (brief_overrides.get("llm_provider") or llm_provider or session.llm_provider or "deepseek").strip()
        session.llm_provider = provider

        msg = (message or "").strip()
        self._append_turn(session, "user", msg, session.state.value)

        if session.state == MarketingState.memory_update and msg:
            session = self._reset_for_new_cycle(session)

        mem_summary = self.memory.summary()
        merged_brief = self._merge_brief(session.brief, brief_overrides, msg, mem_summary)

        if session.state == MarketingState.clarify:
            return self._handle_clarify(session, merged_brief)
        if session.state == MarketingState.brief_confirm:
            return self._handle_brief_confirm(session, merged_brief, msg)
        if session.state == MarketingState.strategy_plan:
            return self._run_strategy_plan(session, merged_brief, msg)
        if session.state == MarketingState.content_draft:
            return self._handle_content_draft(session, merged_brief, msg)
        if session.state == MarketingState.revise:
            return self._handle_revise(session, merged_brief, msg)
        if session.state == MarketingState.publish_ready:
            return self._handle_publish_ready(session, merged_brief, msg)
        if session.state == MarketingState.memory_update:
            return self._finalize_response(
                session,
                MarketingAgentTurnResponse(
                    status=MarketingResponseStatus.memory_saved,
                    state=MarketingState.memory_update,
                    brief=session.brief.model_dump(),
                    strategy=session.strategy,
                    drafts=session.drafts,
                    publish_package=session.publish_package,
                    memory_updates=session.memory_updates,
                    warnings=session.warnings,
                    generation_source=session.generation_source,
                    assistant_message=session.assistant_message or "本轮结果已归档。你可以继续发新任务，我会开始新一轮。",
                    action="new_cycle",
                    session_summary=session.session_summary,
                    handoff_ready=True,
                    session_id=session.id,
                ),
            )
        return self._handle_clarify(session, merged_brief)

    def _persist_session(self, session: MarketingSessionRecord, *, create: bool = False) -> MarketingSessionRecord:
        if create:
            store.create_marketing_session(session)
        else:
            store.upsert_marketing_session(session)
        self.session_store.save(session)
        return session

    def _append_turn(self, session: MarketingSessionRecord, role: str, content: str, state: str) -> None:
        if not content:
            return
        session.turn_history.append(
            {
                "ts": datetime.utcnow().isoformat() + "Z",
                "role": role,
                "state": state,
                "content": content[:8000],
            }
        )
        if len(session.turn_history) > 200:
            session.turn_history = session.turn_history[-200:]

    def _finalize_response(self, session: MarketingSessionRecord, response: MarketingAgentTurnResponse) -> MarketingAgentTurnResponse:
        session.missing_slots = list(response.missing_slots)
        session.next_questions = list(response.next_questions)
        session.evaluator_notes = list(response.evaluator_notes)
        session.memory_updates = list(response.memory_updates)
        session.warnings = list(response.warnings)
        session.generation_source = response.generation_source
        session.assistant_message = response.assistant_message
        session.action = response.action
        session.session_summary = response.session_summary
        session.handoff_ready = response.handoff_ready
        self._append_turn(session, "assistant", response.assistant_message, response.state.value)
        self._persist_session(session)
        return response

    def _merge_brief(
        self,
        current: MarketingBrief,
        overrides: dict[str, Any],
        message: str,
        mem_summary: dict[str, Any],
    ) -> MarketingBrief:
        data = current.model_dump()
        for key in (
            "goal",
            "platform",
            "shop_name",
            "product_name",
            "product_info",
            "target_audience",
            "price_range",
            "success_metric",
            "mode_hint",
        ):
            if key in overrides and overrides[key] is not None:
                data[key] = overrides[key]
        if isinstance(overrides.get("constraints"), list):
            data["constraints"] = overrides["constraints"]
        if isinstance(overrides.get("assets_available"), list):
            data["assets_available"] = overrides["assets_available"]

        brief = MarketingBrief(**data)
        if not brief.product_name.strip() and message:
            brief.product_name = self._extract_product_name(message, brief.product_info)
        if not brief.goal.strip() and message:
            brief.goal = self._infer_goal(message)
        if not brief.target_audience.strip():
            brief.target_audience = self._extract_target_audience(message)
        if not brief.product_info.strip():
            brief.product_info = self._extract_product_info(message)
        if not brief.success_metric.strip():
            brief.success_metric = self._extract_success_metric(message)
        shop = self._extract_shop_name(message)
        if shop:
            brief.shop_name = shop

        shop_profile = mem_summary.get("shop_profile") or {}
        products = shop_profile.get("products") if isinstance(shop_profile, dict) else None
        if isinstance(products, list) and brief.product_name:
            for item in products:
                if isinstance(item, dict) and item.get("name") == brief.product_name:
                    if not brief.product_info:
                        brief.product_info = str(item.get("info", "") or "")
                    if not brief.shop_name:
                        brief.shop_name = str(item.get("shop_name", "") or brief.shop_name)
                    break
        return brief

    def _required_missing_slots(self, brief: MarketingBrief) -> list[str]:
        missing: list[str] = []
        if not brief.product_name.strip():
            missing.append("product_name")
        if not brief.goal.strip():
            missing.append("goal")
        return missing

    def _suggested_slots(self, brief: MarketingBrief) -> list[str]:
        suggested: list[str] = []
        if not brief.product_info.strip():
            suggested.append("product_info")
        if not brief.target_audience.strip():
            suggested.append("target_audience")
        return suggested

    def _handle_clarify(self, session: MarketingSessionRecord, brief: MarketingBrief) -> MarketingAgentTurnResponse:
        required_missing = self._required_missing_slots(brief)
        suggested_missing = self._suggested_slots(brief)
        session.brief = brief
        session.state = MarketingState.clarify if required_missing else MarketingState.brief_confirm
        session.brief_confirmed = False

        if required_missing:
            questions = self._build_slot_questions(required_missing)
            return self._finalize_response(
                session,
                MarketingAgentTurnResponse(
                    status=MarketingResponseStatus.need_more_info,
                    state=MarketingState.clarify,
                    missing_slots=required_missing,
                    brief=brief.model_dump(),
                    next_questions=questions,
                    assistant_message="信息还不够生成营销方案，请先补充：" + "；".join(questions),
                    action="clarify",
                    session_summary=self._session_summary(brief),
                    session_id=session.id,
                ),
            )

        prompt = "已根据你的描述整理 Brief，请核对：\n\n" + self._format_brief_for_user(brief)
        if suggested_missing:
            prompt += "\n\n建议再补充：" + "、".join(suggested_missing) + "，这样生成会更贴合；如果先不补充，也可以直接回复「确认」。"
        else:
            prompt += "\n\n确认无误请回复「确认」或「继续生成」；如需修改可直接说明要改的内容。"
        return self._finalize_response(
            session,
            MarketingAgentTurnResponse(
                status=MarketingResponseStatus.brief_pending,
                state=MarketingState.brief_confirm,
                brief=brief.model_dump(),
                next_questions=self._build_slot_questions(suggested_missing),
                assistant_message=prompt,
                action="confirm_brief",
                session_summary=self._session_summary(brief),
                session_id=session.id,
            ),
        )

    def _handle_brief_confirm(self, session: MarketingSessionRecord, brief: MarketingBrief, message: str) -> MarketingAgentTurnResponse:
        if message and not self._is_confirm(message):
            session.brief = brief
            return self._handle_clarify(session, brief)

        if not message:
            return self._finalize_response(
                session,
                MarketingAgentTurnResponse(
                    status=MarketingResponseStatus.brief_pending,
                    state=MarketingState.brief_confirm,
                    brief=brief.model_dump(),
                    assistant_message="请回复「确认」生成策略，或直接补充/修改 Brief。",
                    action="confirm_brief",
                    session_summary=self._session_summary(brief),
                    session_id=session.id,
                ),
            )

        session.brief = brief
        session.brief_confirmed = True
        session.state = MarketingState.strategy_plan
        return self._run_strategy_plan(session, brief, "")

    def _run_strategy_plan(self, session: MarketingSessionRecord, brief: MarketingBrief, extra_feedback: str) -> MarketingAgentTurnResponse:
        preview = self.ops.build_preview(
            message=self._compose_ops_message(brief, extra_feedback),
            llm_provider=session.llm_provider,
            product_name=brief.product_name,
            product_info=brief.product_info,
            shop_name=brief.shop_name,
            target_platform="xiaohongshu",
        )
        strategy = {
            "content_strategy": preview.get("content_strategy", {}),
            "tool_trace": preview.get("tool_trace", []),
            "product_name": preview.get("product_name", ""),
            "shop_name": preview.get("shop_name", ""),
        }
        drafts = {
            "note_drafts": preview.get("note_drafts", []),
            "asset_plan": preview.get("asset_plan", {}),
        }
        publish_package = {
            "publish_playbook": preview.get("publish_playbook", {}),
            "comment_seed": self._comment_seed(brief),
            "dm_seed": self._dm_seed(brief),
        }
        session.brief = brief
        session.strategy = strategy
        session.drafts = drafts
        session.publish_package = publish_package
        session.evaluator_notes = self._evaluate_package(brief, preview)
        session.warnings = list(preview.get("warnings", []))
        session.generation_source = str(preview.get("generation_source", "fallback"))
        session.state = MarketingState.content_draft
        status = MarketingResponseStatus.revised if extra_feedback else MarketingResponseStatus.planned
        action = "generate_drafts"
        return self._finalize_response(
            session,
            MarketingAgentTurnResponse(
                status=status,
                state=MarketingState.strategy_plan,
                brief=brief.model_dump(),
                strategy=strategy,
                evaluator_notes=session.evaluator_notes,
                warnings=session.warnings,
                generation_source=session.generation_source,
                next_questions=["如需继续生成标题、正文、发布包，请回复「继续生成」；如需改策略，也可以直接提修改意见。"],
                assistant_message="营销策略已经生成。你可以先审阅策略，再回复「继续生成」输出草稿和发布包。",
                action=action,
                session_summary=self._session_summary(brief),
                handoff_ready=False,
                session_id=session.id,
            ),
        )

    def _handle_content_draft(self, session: MarketingSessionRecord, brief: MarketingBrief, message: str) -> MarketingAgentTurnResponse:
        if message and any(token in message for token in _REVISE_HINTS):
            session.state = MarketingState.revise
            return self._handle_revise(session, brief, message)

        if message and not self._is_continue(message):
            session.state = MarketingState.revise
            return self._handle_revise(session, brief, message)

        session.state = MarketingState.publish_ready
        return self._finalize_response(
            session,
            MarketingAgentTurnResponse(
                status=MarketingResponseStatus.drafted,
                state=MarketingState.publish_ready,
                brief=brief.model_dump(),
                strategy=session.strategy,
                drafts=session.drafts,
                publish_package=session.publish_package,
                evaluator_notes=session.evaluator_notes,
                warnings=session.warnings,
                generation_source=session.generation_source,
                assistant_message="已生成标题/正文草稿、素材提示与发布包。如需调整请直接说修改意见；输入「保存记忆」可归档本轮摘要。",
                action="review_or_save",
                session_summary=self._session_summary(brief),
                handoff_ready=True,
                session_id=session.id,
            ),
        )

    def _handle_revise(self, session: MarketingSessionRecord, brief: MarketingBrief, message: str) -> MarketingAgentTurnResponse:
        session.state = MarketingState.strategy_plan
        return self._run_strategy_plan(session, brief, message)

    def _handle_publish_ready(self, session: MarketingSessionRecord, brief: MarketingBrief, message: str) -> MarketingAgentTurnResponse:
        if any(token in message for token in _SAVE_MEMORY_HINTS):
            return self._save_memory_and_finish(session, brief)
        if message and (any(token in message for token in _REVISE_HINTS) or len(message) > 8):
            session.state = MarketingState.revise
            return self._handle_revise(session, brief, message)
        return self._finalize_response(
            session,
            MarketingAgentTurnResponse(
                status=MarketingResponseStatus.publish_ready,
                state=MarketingState.publish_ready,
                brief=brief.model_dump(),
                strategy=session.strategy,
                drafts=session.drafts,
                publish_package=session.publish_package,
                evaluator_notes=session.evaluator_notes,
                warnings=session.warnings,
                generation_source=session.generation_source,
                assistant_message="当前已有完整方案。可继续修改，或输入「保存记忆」归档本轮。",
                action="review_or_save",
                session_summary=self._session_summary(brief),
                handoff_ready=True,
                session_id=session.id,
            ),
        )

    def _save_memory_and_finish(self, session: MarketingSessionRecord, brief: MarketingBrief) -> MarketingAgentTurnResponse:
        summary = self._session_summary(brief) + " 已生成策略、草稿与发布清单。"
        episode = self.memory.add_episode_summary(
            summary,
            goal=brief.goal,
            product_name=brief.product_name,
            shop_name=brief.shop_name,
            tags=["marketing_ops", "xiaohongshu"],
        )
        payload = self.memory.load()
        shop = payload.setdefault("shop_profile", {})
        if not isinstance(shop, dict):
            shop = {}
            payload["shop_profile"] = shop
        products = shop.setdefault("products", [])
        if isinstance(products, list):
            record = {
                "name": brief.product_name,
                "info": brief.product_info,
                "shop_name": brief.shop_name,
                "updated_at": episode["created_at"],
            }
            replaced = False
            for index, item in enumerate(products):
                if isinstance(item, dict) and item.get("name") == brief.product_name:
                    products[index] = record
                    replaced = True
                    break
            if not replaced:
                products.append(record)
        self.memory.save(payload)

        session.state = MarketingState.memory_update
        session.memory_updates = [episode]
        return self._finalize_response(
            session,
            MarketingAgentTurnResponse(
                status=MarketingResponseStatus.memory_saved,
                state=MarketingState.memory_update,
                brief=brief.model_dump(),
                strategy=session.strategy,
                drafts=session.drafts,
                publish_package=session.publish_package,
                memory_updates=[episode],
                evaluator_notes=session.evaluator_notes,
                warnings=session.warnings,
                generation_source=session.generation_source,
                assistant_message="本轮摘要已写入长期记忆（episode_summaries + 商品库）。如果继续发新任务，我会在同一会话里开始新一轮。",
                action="new_cycle",
                session_summary=summary,
                handoff_ready=True,
                session_id=session.id,
            ),
        )

    def _reset_for_new_cycle(self, session: MarketingSessionRecord) -> MarketingSessionRecord:
        session.state = MarketingState.clarify
        session.brief_confirmed = False
        session.brief = MarketingBrief()
        session.strategy = {}
        session.drafts = {}
        session.publish_package = {}
        session.missing_slots = []
        session.next_questions = []
        session.evaluator_notes = []
        session.memory_updates = []
        session.warnings = []
        session.generation_source = ""
        session.assistant_message = ""
        session.action = ""
        session.session_summary = ""
        session.handoff_ready = False
        return session

    def _compose_ops_message(self, brief: MarketingBrief, extra: str) -> str:
        parts = [brief.goal or "小红书商品种草", f"商品：{brief.product_name}"]
        if brief.product_info:
            parts.append(f"详情：{brief.product_info}")
        if brief.target_audience:
            parts.append(f"目标人群：{brief.target_audience}")
        if brief.price_range:
            parts.append(f"价格带：{brief.price_range}")
        if brief.constraints:
            parts.append("约束：" + "；".join(brief.constraints))
        if brief.success_metric:
            parts.append(f"成功指标：{brief.success_metric}")
        if extra.strip():
            parts.append(f"补充反馈：{extra.strip()}")
        return "\n".join(parts)

    def _evaluate_package(self, brief: MarketingBrief, preview: dict[str, Any]) -> list[str]:
        notes: list[str] = []
        if not brief.product_info.strip():
            notes.append("未填写详细卖点，生成内容可能偏泛，建议补充材质、场景、价格带。")
        if not brief.target_audience.strip():
            notes.append("未指定目标人群，建议补充购买场景或核心人群。")
        drafts = preview.get("note_drafts") or []
        if isinstance(drafts, list) and drafts:
            first = drafts[0] if isinstance(drafts[0], dict) else {}
            body = str(first.get("body", ""))
            if len(body) < 80:
                notes.append("正文偏短，可考虑补充使用场景与对比。")
        if preview.get("generation_source") == "fallback":
            notes.append("当前结果包含模板降级内容，建议检查模型配置后再生成一版。")
        if not notes:
            notes.append("结构与字段完整，可按发布清单执行。")
        return notes

    @staticmethod
    def _comment_seed(brief: MarketingBrief) -> str:
        return f"想了解「{brief.product_name}」适不适合自己用，评论区说说你的预算和场景，我按你的情况给建议。"

    @staticmethod
    def _dm_seed(brief: MarketingBrief) -> str:
        return f"你好，如果对「{brief.product_name}」还有细节想确认，可以私信我：大概预算、用途、最在意的点。"

    @staticmethod
    def _infer_goal(text: str) -> str:
        if any(item in text for item in ("转化", "卖货", "下单", "私信", "咨询")):
            return "小红书种草并促进咨询/转化"
        if any(item in text for item in ("曝光", "涨粉", "流量", "引流")):
            return "提升曝光与账号互动"
        return "小红书商品种草与内容运营"

    @staticmethod
    def _extract_shop_name(text: str) -> str:
        match = re.search(r"(?:店铺|店名|店叫)[是为：:\s]*([^\s，。,]{2,30})", text)
        return match.group(1).strip() if match else ""

    def _extract_product_name(self, message: str, product_info: str) -> str:
        extracted = self.ops._extract_product_name(message, product_info)
        if extracted:
            return extracted
        patterns = (
            r"(?:商品|产品)[:：是为]\s*([^\n。，,]{2,40})",
            r"(?:product is|selling|推广|卖)\s+([^\n。，,.]{2,40})",
            r"(?:主推|主营|想做|要做)([^\n。，,]{2,20}?)(?:运营|种草|营销)",
        )
        for pattern in patterns:
            match = re.search(pattern, message, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return ""

    @staticmethod
    def _extract_target_audience(message: str) -> str:
        patterns = (
            r"(?:面向|目标人群|适合)([^\n。；;]{2,30})",
            r"(?:给|针对)([^\n。；;]{2,30})(?:做营销|做运营|种草)",
        )
        for pattern in patterns:
            match = re.search(pattern, message)
            if match:
                return match.group(1).strip("：:，, ")
        return ""

    @staticmethod
    def _extract_product_info(message: str) -> str:
        patterns = (
            r"(?:卖点|特点|优势|详情)[:：]\s*([^\n]{4,120})",
            r"(?:主推|主营)([^\n。]{4,120})",
        )
        for pattern in patterns:
            match = re.search(pattern, message)
            if match:
                return match.group(1).strip()
        return ""

    @staticmethod
    def _extract_success_metric(message: str) -> str:
        if "转化" in message or "咨询" in message:
            return "提升咨询与转化"
        if "曝光" in message or "涨粉" in message:
            return "提升曝光与互动"
        return ""

    @staticmethod
    def _build_slot_questions(slots: list[str]) -> list[str]:
        mapping = {
            "product_name": "请说明要推广的商品名称或品类（例如：保温杯、某款手办）。",
            "goal": "请说明这轮更偏曝光、互动还是咨询/转化。",
            "product_info": "建议补充 1-2 句商品卖点、材质、价格带或使用场景。",
            "target_audience": "建议补充目标人群，例如学生党、通勤人群、手办收藏玩家。",
        }
        return [mapping[item] for item in slots if item in mapping]

    @staticmethod
    def _is_confirm(message: str) -> bool:
        text = (message or "").strip()
        if not text:
            return False
        if _CONFIRM_PATTERNS.search(text):
            return True
        return text.lower() in {"ok", "yes", "y", "confirm", "confirmed"}

    @staticmethod
    def _is_continue(message: str) -> bool:
        text = (message or "").strip()
        if not text:
            return True
        return bool(_CONTINUE_PATTERNS.search(text) or MarketingOpsAgentService._is_confirm(text))

    @staticmethod
    def _session_summary(brief: MarketingBrief) -> str:
        return f"目标：{brief.goal or '小红书商品种草'}；商品：{brief.product_name or '未填'}；店铺：{brief.shop_name or '未填'}。"

    @staticmethod
    def _format_brief_for_user(brief: MarketingBrief) -> str:
        lines = [
            f"- 目标：{brief.goal or '（默认）小红书种草'}",
            f"- 平台：{brief.platform}",
            f"- 店铺：{brief.shop_name or '未填'}",
            f"- 商品：{brief.product_name}",
            f"- 商品信息：{brief.product_info or '未填'}",
            f"- 目标人群：{brief.target_audience or '建议补充'}",
            f"- 价格带：{brief.price_range or '未填'}",
            f"- 成功指标：{brief.success_metric or '未填'}",
        ]
        if brief.constraints:
            lines.append("- 约束：" + "；".join(brief.constraints))
        return "\n".join(lines)
