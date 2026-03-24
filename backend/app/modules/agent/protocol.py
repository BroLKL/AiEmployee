from __future__ import annotations

from app.core.models import AgentSessionRecord, HandoffEnvelope, SubagentRequest, SubagentResult


class SubagentProtocol:
    def build_request(self, session: AgentSessionRecord, *, agent_type: str, goal: str, allowed_tools: list[str], memory_hints: dict) -> SubagentRequest:
        return SubagentRequest(
            agent_type=agent_type,
            goal=goal,
            context={
                "session_id": session.id,
                "target_app": session.target_app,
                "execution_mode": session.execution_mode,
                "device_id": session.device_id,
            },
            constraints=["保持结构化输出", "优先复用长期记忆", "结果可交接"],
            memory_hints=memory_hints,
            allowed_tools=allowed_tools,
            return_schema={"summary": "str", "result": "dict", "memory_updates": "list", "artifacts": "dict"},
        )

    def build_result(
        self,
        *,
        agent_type: str,
        summary: str,
        result: dict,
        memory_updates: list[dict],
        artifacts: dict,
        handoff_ready: bool,
    ) -> SubagentResult:
        return SubagentResult(
            agent_type=agent_type,
            status="ready" if handoff_ready else "partial",
            summary=summary,
            result=result,
            memory_updates=memory_updates,
            artifacts=artifacts,
            handoff_ready=handoff_ready,
        )

    def build_handoff_envelope(
        self,
        session: AgentSessionRecord,
        *,
        agent_type: str,
        goal: str,
        allowed_tools: list[str],
        memory_hints: dict,
        summary: str,
        result: dict,
        memory_updates: list[dict],
        artifacts: dict,
        handoff_ready: bool,
    ) -> HandoffEnvelope:
        request = self.build_request(
            session,
            agent_type=agent_type,
            goal=goal,
            allowed_tools=allowed_tools,
            memory_hints=memory_hints,
        )
        response = self.build_result(
            agent_type=agent_type,
            summary=summary,
            result=result,
            memory_updates=memory_updates,
            artifacts=artifacts,
            handoff_ready=handoff_ready,
        )
        return HandoffEnvelope(
            parent_session_id=session.id,
            request=request,
            result=response,
        )
