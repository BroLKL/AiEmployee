from __future__ import annotations

from pathlib import Path
from threading import Thread
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.core.config import get_settings
from app.core.models import (
    AgentSessionMessage,
    AgentSessionMessageRequest,
    AgentSessionRecord,
    AgentSessionStatus,
    BindDeviceRequest,
    ChatTaskRequest,
    CreateTaskRequest,
    CreateAgentSessionRequest,
    CreateMarketingSessionRequest,
    DeviceActionRequest,
    DevicePlatform,
    DeviceRecord,
    MarketingAgentTurnRequest,
    OpsPreviewRequest,
    TaskRecord,
    TaskStatus,
)
from app.core.store import store
from app.modules.agent.chat_agent import ChatAgentService
from app.modules.agent.orchestrator import AgentOrchestrator
from app.modules.agent.task_intent import parse_task_intent
from app.modules.device.adb_controller import AdbController, MockAndroidController
from app.modules.device.windows_controller import WindowsController
from app.modules.ops.marketing_ops_agent import MarketingOpsAgentService
from app.modules.ops.xhs_ops_agent import XhsOpsAgent
from app.modules.vision.parser import ScreenParser

router = APIRouter()
settings = get_settings()
parser = ScreenParser()
ops_agent = XhsOpsAgent()
chat_agent = ChatAgentService()
marketing_ops_agent = MarketingOpsAgentService()


def _get_controller(platform: DevicePlatform, use_mock: bool):
    if platform == DevicePlatform.windows:
        if use_mock:
            return MockAndroidController(), True
        return WindowsController(), False
    if use_mock:
        return MockAndroidController(), True
    return AdbController(), False


@router.post("/devices/bind")
def bind_device(req: BindDeviceRequest):
    controller, is_mock = _get_controller(req.platform, req.mock)
    if not is_mock:
        devices = controller.list_devices()
        if req.device_id not in devices:
            raise HTTPException(status_code=400, detail=f"设备未连接: {req.device_id}")
    record = DeviceRecord(
        id=req.device_id,
        alias=req.alias or req.device_id,
        platform=req.platform,
        is_mock=req.mock,
    )
    store.upsert_device(record)
    return record


@router.get("/devices")
def list_devices():
    return store.list_devices()


@router.get("/devices/{device_id}/status")
def device_status(device_id: str):
    device = store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    return {"device": device}


@router.post("/devices/{device_id}/screenshot")
def device_screenshot(device_id: str):
    device = store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    controller, _ = _get_controller(device.platform, device.is_mock)
    path = controller.screenshot(device_id)
    return {"device_id": device_id, "screenshot_path": path}


@router.post("/devices/{device_id}/observe")
def device_observe(device_id: str):
    device = store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    controller, _ = _get_controller(device.platform, device.is_mock)
    screenshot_path = controller.screenshot(device_id)
    observation = parser.parse(screenshot_path)
    return observation


@router.get("/devices/{device_id}/probe")
def device_probe(device_id: str):
    device = store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    controller, _ = _get_controller(device.platform, device.is_mock)
    screenshot_path = controller.screenshot(device_id)
    observation = parser.parse(screenshot_path)
    pointer = {}
    if hasattr(controller, "get_pointer"):
        pointer = controller.get_pointer(device_id)  # type: ignore[attr-defined]
    return {"device_id": device_id, "platform": device.platform, "pointer": pointer, "observation": observation}


@router.post("/devices/{device_id}/actions")
def device_action(device_id: str, req: DeviceActionRequest):
    device = store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")
    controller, _ = _get_controller(device.platform, device.is_mock)
    action = req.action.lower()
    if action == "tap":
        if req.x is None or req.y is None:
            raise HTTPException(status_code=400, detail="tap 缺少坐标")
        controller.tap(device_id, req.x, req.y)
    elif action == "input":
        if req.text is None:
            raise HTTPException(status_code=400, detail="input 缺少文本")
        controller.input_text(device_id, req.text)
    elif action == "swipe":
        controller.swipe(device_id, req.x or 500, req.y or 1400, req.x2 or 500, req.y2 or 600, req.duration_ms)
    elif action == "move":
        if req.x is None or req.y is None:
            raise HTTPException(status_code=400, detail="move 缺少坐标")
        if not hasattr(controller, "move"):
            raise HTTPException(status_code=400, detail="当前设备不支持 move")
        controller.move(device_id, req.x, req.y)  # type: ignore[attr-defined]
    else:
        raise HTTPException(status_code=400, detail=f"不支持动作: {req.action}")
    return {"ok": True, "device_id": device_id, "action": action}


@router.post("/tasks")
def create_task(req: CreateTaskRequest):
    if not store.get_device(req.device_id):
        raise HTTPException(status_code=404, detail="设备未绑定")
    task = TaskRecord(id=str(uuid4()), request=req)
    store.create_task(task)
    return task


@router.post("/tasks/from-chat")
def create_task_from_chat(req: ChatTaskRequest):
    device = store.get_device(req.device_id)
    if not device:
        raise HTTPException(status_code=404, detail="设备未绑定")

    intent = parse_task_intent(req.message, req.llm_provider)
    task_req = CreateTaskRequest(
        device_id=req.device_id,
        target_app=req.target_app or intent.get("app_hint", "xiaohongshu_web"),
        keyword=intent.get("keyword", "销售线索"),
        search_term=intent.get("search_term", intent.get("keyword", "销售线索")),
        execution_mode=req.execution_mode,
        llm_provider=req.llm_provider,
        max_steps=req.max_steps,
        require_contact=bool(intent.get("require_contact", False)),
        exclude_ads=True,
        customer_intent_required=True,
        target_leads=int(intent.get("target_leads", 3)),
    )
    task = TaskRecord(id=str(uuid4()), request=task_req)
    store.create_task(task)
    return {
        "task": task,
        "intent": intent,
    }


@router.post("/agent/sessions")
def create_agent_session(req: CreateAgentSessionRequest):
    device = store.get_device(req.device_id)
    if not device:
        raise HTTPException(status_code=404, detail="设备未绑定")
    session = AgentSessionRecord(
        id=str(uuid4()),
        device_id=req.device_id,
        execution_mode=req.execution_mode,
        llm_provider=req.llm_provider,
        target_app=req.target_app,
    )
    store.create_session(session)
    return session


@router.get("/agent/sessions")
def list_agent_sessions():
    return store.list_sessions()


@router.get("/agent/sessions/{session_id}")
def get_agent_session(session_id: str):
    session = store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    return session


@router.get("/agent/memory")
def get_agent_memory():
    return chat_agent.memory.summary()


@router.post("/agent/marketing/sessions")
def create_marketing_session(req: CreateMarketingSessionRequest):
    session = marketing_ops_agent.create_session(llm_provider=req.llm_provider)
    return session


@router.get("/agent/marketing/sessions")
def list_marketing_sessions():
    return marketing_ops_agent.list_sessions()


@router.get("/agent/marketing/sessions/{session_id}")
def get_marketing_session(session_id: str):
    session = marketing_ops_agent.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="营销会话不存在")
    return session


@router.post("/agent/marketing/turn")
def marketing_turn(req: MarketingAgentTurnRequest):
    return marketing_ops_agent.turn(
        session_id=req.session_id,
        message=req.message,
        brief_overrides=dict(req.brief_overrides) if req.brief_overrides else {},
        llm_provider=req.llm_provider,
    )


@router.post("/agent/sessions/{session_id}/messages")
def send_agent_message(session_id: str, req: AgentSessionMessageRequest):
    session = store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    if session.status == AgentSessionStatus.running:
        raise HTTPException(status_code=400, detail="会话正在执行中，请稍后")
    store.append_session_message(
        session_id,
        AgentSessionMessage(
            id=str(uuid4()),
            role="user",
            content=req.content,
        ),
    )
    store.update_session_status(session_id, AgentSessionStatus.created)
    chat_agent.start_session_run(session_id)
    return {"ok": True, "session_id": session_id, "status": "running"}


@router.post("/ops/preview")
def ops_preview(req: OpsPreviewRequest):
    preview = ops_agent.build_preview(
        message=req.message,
        llm_provider=req.llm_provider,
        product_name=req.product_name,
        product_info=req.product_info,
        shop_name=req.shop_name,
        target_platform=req.target_platform,
    )
    return preview


@router.get("/tasks")
def list_tasks():
    return store.list_tasks()


@router.post("/tasks/{task_id}/start")
def start_task(task_id: str):
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    device = store.get_device(task.request.device_id)
    if not device:
        raise HTTPException(status_code=404, detail="任务设备不存在")

    controller, _ = _get_controller(device.platform, device.is_mock or task.request.execution_mode == "mock")
    orchestrator = AgentOrchestrator(controller)
    thread = Thread(target=orchestrator.run_task, args=(task,), daemon=True)
    thread.start()
    return {"ok": True, "task_id": task_id, "status": "running"}


@router.post("/tasks/{task_id}/pause")
def pause_task(task_id: str):
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    store.update_task_status(task_id, TaskStatus.paused)
    return {"ok": True, "task_id": task_id, "status": "paused"}


@router.get("/tasks/{task_id}/events")
def task_events(task_id: str):
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"task_id": task_id, "status": task.status, "events": task.events}


@router.get("/tasks/{task_id}/result")
def task_result(task_id: str):
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"task_id": task_id, "status": task.status, "result": task.result}


@router.get("/tasks/{task_id}/report")
def task_report(task_id: str, fmt: str = "markdown"):
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not task.report_paths:
        raise HTTPException(status_code=404, detail="报告尚未生成")
    key = "json" if fmt.lower() == "json" else "markdown"
    file_path = task.report_paths.get(key)
    if not file_path or not Path(file_path).exists():
        raise HTTPException(status_code=404, detail="报告文件不存在")
    media_type = "application/json" if key == "json" else "text/markdown"
    return FileResponse(path=file_path, media_type=media_type, filename=Path(file_path).name)


@router.get("/artifacts")
def artifacts(path: str):
    file_path = Path(path).resolve()
    runtime = settings.runtime_dir.resolve()
    if not str(file_path).startswith(str(runtime)):
        raise HTTPException(status_code=403, detail="非法文件路径")
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(path=str(file_path), filename=file_path.name)
