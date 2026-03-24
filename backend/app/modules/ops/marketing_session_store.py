from __future__ import annotations

import json
from pathlib import Path

from app.core.config import get_settings
from app.core.models import MarketingSessionRecord


class MarketingSessionStore:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_dir = self.settings.runtime_dir / "marketing_sessions"
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save(self, session: MarketingSessionRecord) -> MarketingSessionRecord:
        path = self._path(session.id)
        path.write_text(session.model_dump_json(indent=2), encoding="utf-8")
        return session

    def load(self, session_id: str) -> MarketingSessionRecord | None:
        path = self._path(session_id)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return MarketingSessionRecord(**payload)
        except Exception:
            return None

    def list(self) -> list[MarketingSessionRecord]:
        sessions: list[MarketingSessionRecord] = []
        for path in self.base_dir.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                sessions.append(MarketingSessionRecord(**payload))
            except Exception:
                continue
        sessions.sort(key=lambda item: item.updated_at, reverse=True)
        return sessions

    def _path(self, session_id: str) -> Path:
        return self.base_dir / f"{session_id}.json"
