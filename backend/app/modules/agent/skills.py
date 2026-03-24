from __future__ import annotations

from app.core.models import AgentSessionRecord
from app.modules.agent.skill_registry import SkillDefinition


def _last_user_text(session: AgentSessionRecord) -> str:
    for message in reversed(session.messages):
        if message.role == "user":
            return message.content.lower()
    return ""


def _last_tool_name(session: AgentSessionRecord) -> str:
    if not session.messages:
        return ""
    for message in reversed(session.messages):
        if message.kind == "tool_result":
            return str(message.meta.get("tool", ""))
    return ""


def _score_lead_generation(session: AgentSessionRecord) -> int:
    text = _last_user_text(session)
    score = 0
    for word in ["客户", "潜客", "买家", "线索", "联系方式"]:
        if word in text:
            score += 3
    if _last_tool_name(session) in {"parse_lead_intent", "collect_xhs_leads"}:
        score += 4
    return score


def _score_marketing_ops(session: AgentSessionRecord) -> int:
    text = _last_user_text(session)
    score = 0
    for word in ["运营", "笔记", "种草", "视频", "宣传", "发布", "小红书"]:
        if word in text:
            score += 2
    if _last_tool_name(session) == "generate_ops_plan":
        score += 4
    return score


def _score_tool_setup(session: AgentSessionRecord) -> int:
    text = _last_user_text(session)
    score = 0
    for word in ["安装", "下载", "依赖", "工具", "浏览器", "playwright", "npm", "pip"]:
        if word in text:
            score += 2
    if _last_tool_name(session) == "install_tool":
        score += 4
    return score


def _score_memory_management(session: AgentSessionRecord) -> int:
    text = _last_user_text(session)
    score = 0
    for word in ["记住", "长期", "偏好", "习惯", "店铺名", "商家名"]:
        if word in text:
            score += 2
    if _last_tool_name(session) in {"read_memory", "write_memory"}:
        score += 3
    return score


def build_chat_agent_skills() -> list[SkillDefinition]:
    return [
        SkillDefinition(
            id="lead_generation",
            name="销售线索挖掘",
            description="面向找客户、筛潜客、收集联系方式等任务。",
            when_to_use="用户要找客户、潜客、购买意向或联系方式时。",
            tool_ids=("parse_lead_intent", "collect_xhs_leads", "read_memory", "write_memory"),
            output_schema={"leads": "list", "lead_summary": "dict"},
            matcher=_score_lead_generation,
        ),
        SkillDefinition(
            id="marketing_ops",
            name="小红书运营规划",
            description="面向种草、内容策略、素材规划和发布建议。",
            when_to_use="用户要做小红书运营、写笔记、做视频、出内容方案时。",
            tool_ids=("generate_ops_plan", "read_memory", "write_memory"),
            output_schema={"content_strategy": "dict", "note_drafts": "list"},
            matcher=_score_marketing_ops,
        ),
        SkillDefinition(
            id="tool_setup",
            name="工具安装与环境准备",
            description="面向安装依赖、补浏览器、准备执行环境。",
            when_to_use="用户要求安装工具、下载依赖或补充浏览器环境时。",
            tool_ids=("read_memory", "install_tool", "write_memory"),
            output_schema={"tool_name": "str", "verified": "bool"},
            matcher=_score_tool_setup,
        ),
        SkillDefinition(
            id="memory_management",
            name="长期记忆管理",
            description="面向保存长期偏好、店铺信息和经验笔记。",
            when_to_use="用户明确要求记住偏好、店铺资料或长期规则时。",
            tool_ids=("read_memory", "write_memory"),
            output_schema={"profile_update": "dict", "note": "dict"},
            matcher=_score_memory_management,
        ),
    ]
