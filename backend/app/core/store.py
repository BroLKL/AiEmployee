from __future__ import annotations

from datetime import datetime
from threading import Lock

from app.core.models import (
    AgentSessionMessage,
    AgentSessionRecord,
    AgentSessionStatus,
    DeviceRecord,
    MarketingSessionRecord,
    TaskRecord,
    TaskStatus,
)
from app.modules.agent.agent_session_store import AgentSessionStore


class MemoryStore:
    def __init__(self) -> None:
        self._devices: dict[str, DeviceRecord] = {}
        self._tasks: dict[str, TaskRecord] = {}
        self._sessions: dict[str, AgentSessionRecord] = {}
        self._marketing_sessions: dict[str, MarketingSessionRecord] = {}
        self._session_store = AgentSessionStore()
        self._lock = Lock()

    def upsert_device(self, device: DeviceRecord) -> DeviceRecord:
        with self._lock:
            device.last_seen_at = datetime.utcnow()
            self._devices[device.id] = device
            return self._devices[device.id]

    def get_device(self, device_id: str) -> DeviceRecord | None:
        return self._devices.get(device_id)

    def list_devices(self) -> list[DeviceRecord]:
        return list(self._devices.values())

    def create_task(self, task: TaskRecord) -> TaskRecord:
        with self._lock:
            self._tasks[task.id] = task
            return task

    def get_task(self, task_id: str) -> TaskRecord | None:
        return self._tasks.get(task_id)

    def list_tasks(self) -> list[TaskRecord]:
        return list(self._tasks.values())

    def append_task_event(self, task_id: str, event: dict) -> None:
        with self._lock:
            task = self._tasks[task_id]
            task.events.append(event)
            task.updated_at = datetime.utcnow()

    def update_task_status(self, task_id: str, status: TaskStatus) -> None:
        with self._lock:
            task = self._tasks[task_id]
            task.status = status
            task.updated_at = datetime.utcnow()

    def update_task_result(self, task_id: str, result: dict, report_paths: dict[str, str]) -> None:
        with self._lock:
            task = self._tasks[task_id]
            task.result = result
            task.report_paths = report_paths
            task.updated_at = datetime.utcnow()

    def create_session(self, session: AgentSessionRecord) -> AgentSessionRecord:
        with self._lock:
            self._sessions[session.id] = session
            self._session_store.save(session)
            return session

    def get_session(self, session_id: str) -> AgentSessionRecord | None:
        session = self._sessions.get(session_id)
        if session:
            return session
        loaded = self._session_store.load(session_id)
        if loaded:
            self._sessions[session_id] = loaded
        return loaded

    def list_sessions(self) -> list[AgentSessionRecord]:
        sessions = {session.id: session for session in self._session_store.list()}
        sessions.update(self._sessions)
        return sorted(sessions.values(), key=lambda item: item.updated_at, reverse=True)

    def append_session_message(self, session_id: str, message: AgentSessionMessage) -> None:
        with self._lock:
            session = self._get_or_load_session(session_id)
            session.messages.append(message)
            session.updated_at = datetime.utcnow()
            self._session_store.save(session)

    def append_session_tool_call(self, session_id: str, payload: dict) -> None:
        with self._lock:
            session = self._get_or_load_session(session_id)
            session.tool_calls.append(payload)
            session.updated_at = datetime.utcnow()
            self._session_store.save(session)

    def update_session_status(self, session_id: str, status: AgentSessionStatus) -> None:
        with self._lock:
            session = self._get_or_load_session(session_id)
            session.status = status
            session.updated_at = datetime.utcnow()
            self._session_store.save(session)

    def update_session_result(self, session_id: str, result: dict) -> None:
        with self._lock:
            session = self._get_or_load_session(session_id)
            session.result = result
            session.updated_at = datetime.utcnow()
            self._session_store.save(session)

    def update_session_artifacts(self, session_id: str, artifacts: dict) -> None:
        with self._lock:
            session = self._get_or_load_session(session_id)
            session.artifacts = artifacts
            session.updated_at = datetime.utcnow()
            self._session_store.save(session)

    def update_session_memory(self, session_id: str, memory_updates: list[dict], session_summary: str) -> None:
        with self._lock:
            session = self._get_or_load_session(session_id)
            session.memory_updates = memory_updates
            session.session_summary = session_summary
            session.updated_at = datetime.utcnow()
            self._session_store.save(session)

    def append_session_trace(self, session_id: str, payload: dict) -> None:
        with self._lock:
            session = self._get_or_load_session(session_id)
            session.trace_events.append(payload)
            session.updated_at = datetime.utcnow()
            self._session_store.save(session)

    def create_marketing_session(self, session: MarketingSessionRecord) -> MarketingSessionRecord:
        with self._lock:
            self._marketing_sessions[session.id] = session
            return session

    def get_marketing_session(self, session_id: str) -> MarketingSessionRecord | None:
        return self._marketing_sessions.get(session_id)

    def upsert_marketing_session(self, session: MarketingSessionRecord) -> MarketingSessionRecord:
        with self._lock:
            session.updated_at = datetime.utcnow()
            self._marketing_sessions[session.id] = session
            return session

    def list_marketing_sessions(self) -> list[MarketingSessionRecord]:
        return list(self._marketing_sessions.values())

    def _get_or_load_session(self, session_id: str) -> AgentSessionRecord:
        session = self._sessions.get(session_id)
        if session:
            return session
        loaded = self._session_store.load(session_id)
        if not loaded:
            raise KeyError(f"会话不存在: {session_id}")
        self._sessions[session_id] = loaded
        return loaded


store = MemoryStore()
