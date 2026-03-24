from __future__ import annotations

from typing import Any

from app.modules.agent.tool_registry import ToolDefinition


def build_chat_agent_tools(handlers: dict[str, Any]) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            id="parse_lead_intent",
            description="解析销售线索挖掘意图，产出搜索词、筛选词和目标线索数。",
            input_schema={"message": "str"},
            output_schema={
                "goal": "str",
                "keyword": "str",
                "search_term": "str",
                "target_audience": "str",
                "target_leads": "int",
            },
            side_effect_level="readonly",
            allowed_agent_types=("chat",),
            handler=handlers["parse_lead_intent"],
        ),
        ToolDefinition(
            id="collect_xhs_leads",
            description="调用现有小红书线索采集流程，返回潜客、报告路径和摘要。",
            input_schema={
                "keyword": "str",
                "search_term": "str",
                "target_leads": "int",
                "require_contact": "bool",
            },
            output_schema={
                "task_id": "str",
                "leads": "list",
                "lead_summary": "dict",
                "report_paths": "dict",
            },
            side_effect_level="external_action",
            allowed_agent_types=("chat",),
            handler=handlers["collect_xhs_leads"],
        ),
        ToolDefinition(
            id="read_memory",
            description="按当前用户请求召回相关长期记忆、历史摘要和已安装工具。",
            input_schema={"query": "str?"},
            output_schema={
                "relevant_notes": "list",
                "relevant_episodes": "list",
                "preferences": "dict",
                "installed_tools": "list",
            },
            side_effect_level="readonly",
            allowed_agent_types=("chat",),
            handler=handlers["read_memory"],
        ),
        ToolDefinition(
            id="write_memory",
            description="把长期偏好、店铺资料或经验笔记写入长期记忆。",
            input_schema={
                "category": "str",
                "key": "str?",
                "value": "any?",
                "content": "str",
                "tags": "list[str]?",
            },
            output_schema={"status": "str", "profile_update": "dict?", "note": "dict?"},
            side_effect_level="state_mutation",
            allowed_agent_types=("chat",),
            handler=handlers["write_memory"],
        ),
        ToolDefinition(
            id="install_tool",
            description="安装并验证 Python、Node.js 或 Playwright 依赖。",
            input_schema={"manager": "str", "package_name": "str"},
            output_schema={
                "status": "str",
                "manager": "str",
                "tool_name": "str",
                "verified": "bool",
            },
            side_effect_level="environment_mutation",
            allowed_agent_types=("chat",),
            handler=handlers["install_tool"],
        ),
        ToolDefinition(
            id="generate_ops_plan",
            description="生成小红书运营策略、素材规划和笔记草稿。",
            input_schema={
                "message": "str",
                "product_name": "str?",
                "product_info": "str?",
                "shop_name": "str?",
            },
            output_schema={
                "content_strategy": "dict",
                "asset_plan": "dict",
                "note_drafts": "list",
                "publish_playbook": "dict",
            },
            side_effect_level="readonly",
            allowed_agent_types=("chat",),
            handler=handlers["generate_ops_plan"],
        ),
    ]
