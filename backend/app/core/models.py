from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class DevicePlatform(str, Enum):
    android = "android"
    windows = "windows"


class TaskStatus(str, Enum):
    created = "created"
    running = "running"
    paused = "paused"
    done = "done"
    failed = "failed"


class AgentSessionStatus(str, Enum):
    created = "created"
    running = "running"
    waiting = "waiting"
    done = "done"
    failed = "failed"


class ActionType(str, Enum):
    tap = "tap"
    input = "input"
    swipe = "swipe"
    wait = "wait"
    stop = "stop"


class BindDeviceRequest(BaseModel):
    device_id: str
    alias: str | None = None
    platform: DevicePlatform = DevicePlatform.android
    mock: bool = False


class DeviceActionRequest(BaseModel):
    action: str
    x: int | None = None
    y: int | None = None
    x2: int | None = None
    y2: int | None = None
    text: str | None = None
    duration_ms: int = 300


class DeviceRecord(BaseModel):
    id: str
    alias: str
    platform: DevicePlatform
    is_mock: bool = False
    last_seen_at: datetime = Field(default_factory=datetime.utcnow)


class CreateTaskRequest(BaseModel):
    device_id: str
    target_app: str = "xiaohongshu_web"
    keyword: str = ""
    search_term: str = ""
    execution_mode: str = "mock"
    llm_provider: str = "deepseek"
    max_steps: int = 20
    require_contact: bool = False
    exclude_ads: bool = True
    customer_intent_required: bool = True
    target_leads: int = 3


class ChatTaskRequest(BaseModel):
    message: str
    device_id: str
    execution_mode: str = "mock"
    llm_provider: str = "deepseek"
    target_app: str = "xiaohongshu_web"
    max_steps: int = 20


class OpsPreviewRequest(BaseModel):
    message: str
    llm_provider: str = "deepseek"
    product_name: str = ""
    product_info: str = ""
    shop_name: str = ""
    target_platform: str = "xiaohongshu"


class CreateAgentSessionRequest(BaseModel):
    device_id: str
    execution_mode: str = "real"
    llm_provider: str = "deepseek"
    target_app: str = "xiaohongshu_web"


class AgentSessionMessageRequest(BaseModel):
    content: str


class AgentSessionMessage(BaseModel):
    id: str
    role: str
    content: str
    kind: str = "message"
    created_at: datetime = Field(default_factory=datetime.utcnow)
    meta: dict[str, Any] = Field(default_factory=dict)


class AgentSessionRecord(BaseModel):
    id: str
    device_id: str
    execution_mode: str = "real"
    llm_provider: str = "deepseek"
    target_app: str = "xiaohongshu_web"
    status: AgentSessionStatus = AgentSessionStatus.created
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    messages: list[AgentSessionMessage] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)
    artifacts: dict[str, Any] = Field(default_factory=dict)
    memory_updates: list[dict[str, Any]] = Field(default_factory=list)
    trace_events: list[dict[str, Any]] = Field(default_factory=list)
    session_summary: str = ""


class TraceEvent(BaseModel):
    id: str
    ts: datetime = Field(default_factory=datetime.utcnow)
    kind: str
    message: str = ""
    skill_id: str = ""
    tool_id: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class SubagentRequest(BaseModel):
    agent_type: str
    goal: str
    context: dict[str, Any] = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    memory_hints: dict[str, Any] = Field(default_factory=dict)
    allowed_tools: list[str] = Field(default_factory=list)
    return_schema: dict[str, Any] = Field(default_factory=dict)


class SubagentResult(BaseModel):
    agent_type: str
    status: str = "ready"
    summary: str = ""
    result: dict[str, Any] = Field(default_factory=dict)
    memory_updates: list[dict[str, Any]] = Field(default_factory=list)
    artifacts: dict[str, Any] = Field(default_factory=dict)
    handoff_ready: bool = False


class HandoffEnvelope(BaseModel):
    parent_session_id: str
    child_session_id: str = ""
    request: SubagentRequest
    result: SubagentResult | None = None


class MarketingState(str, Enum):
    """小红书营销运营 Agent 状态机阶段。"""

    clarify = "clarify"
    brief_confirm = "brief_confirm"
    strategy_plan = "strategy_plan"
    content_draft = "content_draft"
    revise = "revise"
    publish_ready = "publish_ready"
    memory_update = "memory_update"


class MarketingResponseStatus(str, Enum):
    need_more_info = "need_more_info"
    brief_pending = "brief_pending"
    planned = "planned"
    drafted = "drafted"
    revised = "revised"
    publish_ready = "publish_ready"
    memory_saved = "memory_saved"


class MarketingBrief(BaseModel):
    goal: str = ""
    platform: str = "xiaohongshu"
    shop_name: str = ""
    product_name: str = ""
    product_info: str = ""
    target_audience: str = ""
    price_range: str = ""
    constraints: list[str] = Field(default_factory=list)
    success_metric: str = ""
    assets_available: list[str] = Field(default_factory=list)
    mode_hint: str = ""


class MarketingAgentTurnRequest(BaseModel):
    session_id: str | None = None
    message: str = ""
    brief_overrides: dict[str, Any] = Field(default_factory=dict)
    llm_provider: str = "deepseek"


class MarketingAgentTurnResponse(BaseModel):
    status: MarketingResponseStatus
    state: MarketingState
    missing_slots: list[str] = Field(default_factory=list)
    brief: dict[str, Any] = Field(default_factory=dict)
    strategy: dict[str, Any] = Field(default_factory=dict)
    drafts: dict[str, Any] = Field(default_factory=dict)
    publish_package: dict[str, Any] = Field(default_factory=dict)
    memory_updates: list[dict[str, Any]] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    assistant_message: str = ""
    evaluator_notes: list[str] = Field(default_factory=list)
    generation_source: str = ""
    warnings: list[str] = Field(default_factory=list)
    action: str = ""
    session_summary: str = ""
    handoff_ready: bool = False
    session_id: str = ""


class MarketingSessionRecord(BaseModel):
    id: str
    llm_provider: str = "deepseek"
    state: MarketingState = MarketingState.clarify
    brief: MarketingBrief = Field(default_factory=MarketingBrief)
    strategy: dict[str, Any] = Field(default_factory=dict)
    drafts: dict[str, Any] = Field(default_factory=dict)
    publish_package: dict[str, Any] = Field(default_factory=dict)
    brief_confirmed: bool = False
    turn_history: list[dict[str, Any]] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    evaluator_notes: list[str] = Field(default_factory=list)
    memory_updates: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generation_source: str = ""
    assistant_message: str = ""
    action: str = ""
    session_summary: str = ""
    handoff_ready: bool = False
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class CreateMarketingSessionRequest(BaseModel):
    llm_provider: str = "deepseek"


class TaskRecord(BaseModel):
    id: str
    status: TaskStatus = TaskStatus.created
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    request: CreateTaskRequest
    events: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)
    report_paths: dict[str, str] = Field(default_factory=dict)


class UIElement(BaseModel):
    text: str = ""
    x1: int
    y1: int
    x2: int
    y2: int
    clickable: bool = True


class ScreenObservation(BaseModel):
    screenshot_path: str
    ocr_lines: list[str] = Field(default_factory=list)
    elements: list[UIElement] = Field(default_factory=list)


class AgentAction(BaseModel):
    action: ActionType
    reason: str = ""
    x: int | None = None
    y: int | None = None
    text: str | None = None
    x2: int | None = None
    y2: int | None = None
    duration_ms: int = 300
