from __future__ import annotations

from app.core.models import AgentSessionRecord
from app.modules.agent.persistent_memory import PersistentMemory
from app.modules.agent.session_summarizer import SessionSummarizer


class ContextManager:
    def __init__(self, memory: PersistentMemory, summarizer: SessionSummarizer) -> None:
        self.memory = memory
        self.summarizer = summarizer

    def build(self, session: AgentSessionRecord, recent_message_limit: int = 8, recent_tool_limit: int = 4) -> dict:
        recent_messages = [
            {
                "role": message.role if message.role in {"user", "assistant", "tool"} else "assistant",
                "content": message.content,
                "kind": message.kind,
            }
            for message in session.messages[-recent_message_limit:]
        ]
        recent_tool_calls = session.tool_calls[-recent_tool_limit:]
        last_user_message = next((message.content for message in reversed(session.messages) if message.role == "user"), "")
        session_summary = self.summarizer.summarize_session(
            session,
            recent_message_limit=recent_message_limit,
            recent_tool_limit=recent_tool_limit,
        )
        memory_context = self.memory.recall(query=last_user_message, target_app=session.target_app)
        return {
            "last_user_message": last_user_message,
            "session_summary": session_summary,
            "recent_messages": recent_messages,
            "recent_tool_calls": recent_tool_calls,
            "memory_context": memory_context,
            "active_task_state": {
                "device_id": session.device_id,
                "execution_mode": session.execution_mode,
                "target_app": session.target_app,
                "status": session.status.value if hasattr(session.status, "value") else str(session.status),
            },
        }
