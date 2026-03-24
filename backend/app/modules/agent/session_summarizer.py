from __future__ import annotations

from app.core.models import AgentSessionMessage, AgentSessionRecord


class SessionSummarizer:
    def summarize_messages(self, messages: list[AgentSessionMessage], limit: int = 8) -> str:
        if not messages:
            return ""
        items = messages[-limit:]
        parts: list[str] = []
        for item in items:
            role = "用户" if item.role == "user" else "Agent"
            snippet = item.content.strip().replace("\n", " ")
            if len(snippet) > 80:
                snippet = snippet[:77] + "..."
            parts.append(f"{role}：{snippet}")
        return " | ".join(parts)

    def summarize_tool_calls(self, tool_calls: list[dict], limit: int = 5) -> str:
        if not tool_calls:
            return ""
        parts: list[str] = []
        for item in tool_calls[-limit:]:
            tool = str(item.get("tool", ""))
            preview = item.get("result_preview", {})
            preview_text = str(preview).replace("\n", " ")
            if len(preview_text) > 120:
                preview_text = preview_text[:117] + "..."
            parts.append(f"{tool} => {preview_text}")
        return " | ".join(parts)

    def summarize_session(self, session: AgentSessionRecord, recent_message_limit: int = 8, recent_tool_limit: int = 5) -> str:
        old_messages = session.messages[:-recent_message_limit] if len(session.messages) > recent_message_limit else []
        old_tool_calls = session.tool_calls[:-recent_tool_limit] if len(session.tool_calls) > recent_tool_limit else []

        sections: list[str] = []
        if session.session_summary.strip():
            sections.append(session.session_summary.strip())
        message_summary = self.summarize_messages(old_messages, limit=recent_message_limit)
        if message_summary:
            sections.append(f"历史对话摘要：{message_summary}")
        tool_summary = self.summarize_tool_calls(old_tool_calls, limit=recent_tool_limit)
        if tool_summary:
            sections.append(f"历史工具摘要：{tool_summary}")
        return "\n".join(section for section in sections if section).strip()
