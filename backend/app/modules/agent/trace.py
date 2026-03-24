from __future__ import annotations

from uuid import uuid4

from app.core.models import TraceEvent


class TraceLogger:
    def event(
        self,
        *,
        kind: str,
        message: str = "",
        skill_id: str = "",
        tool_id: str = "",
        data: dict | None = None,
    ) -> dict:
        event = TraceEvent(
            id=str(uuid4()),
            kind=kind,
            message=message,
            skill_id=skill_id,
            tool_id=tool_id,
            data=data or {},
        )
        return event.model_dump()
