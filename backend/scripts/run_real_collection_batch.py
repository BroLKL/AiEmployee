from __future__ import annotations

import json
import time
from dataclasses import dataclass

import httpx


BASE_URL = "http://127.0.0.1:8010"
DEVICE_ID = "windows-local-001"


@dataclass
class Case:
    name: str
    message: str
    target_leads: int = 3


CASES: list[Case] = [
    Case("kafka_figure", "寻找三位有意购买卡芙卡手办的潜在客户联系方式。"),
    Case("liuying_figure", "寻找三位有意购买流萤手办的潜在客户联系方式。"),
    Case("switch_console", "寻找三位有意购买Switch游戏机的潜在客户联系方式。"),
    Case("car_extinguisher", "寻找三位有意购买车载灭火器的潜在客户联系方式。"),
    Case("apple_watch", "寻找三位有意购买Apple Watch手表的潜在客户联系方式。"),
    Case("xiaomi_phone", "寻找三位有意购买小米14手机的潜在客户联系方式。"),
    Case("english_course", "寻找三位有意购买考研英语课程的潜在客户联系方式。"),
    Case("photo_course", "寻找三位有意购买摄影培训课程的潜在客户联系方式。"),
    Case("labubu", "寻找三位有意购买LABUBU手办的潜在客户联系方式。"),
    Case("keyboard", "寻找三位有意购买机械键盘的潜在客户联系方式。"),
]


def bind_device(client: httpx.Client) -> None:
    payload = {
        "device_id": DEVICE_ID,
        "alias": "Windows本机",
        "platform": "windows",
        "mock": False,
    }
    client.post(f"{BASE_URL}/devices/bind", json=payload, timeout=20)


def wait_task_finish(client: httpx.Client, task_id: str, timeout_seconds: int = 420) -> dict:
    deadline = time.time() + timeout_seconds
    last_status = "created"
    while time.time() < deadline:
        task_list = client.get(f"{BASE_URL}/tasks", timeout=20).json()
        task = next((x for x in task_list if x.get("id") == task_id), {}) if isinstance(task_list, list) else {}
        last_status = str(task.get("status", ""))
        if last_status in {"done", "failed", "paused"}:
            break
        time.sleep(3)
    result = client.get(f"{BASE_URL}/tasks/{task_id}/result", timeout=20).json()
    return {"status": last_status, "result": result}


def run_case(client: httpx.Client, case: Case) -> dict:
    req = {
        "device_id": DEVICE_ID,
        "message": case.message,
        "execution_mode": "real",
        "llm_provider": "deepseek",
        "target_app": "xiaohongshu_web",
        "max_steps": 20,
    }
    created = client.post(f"{BASE_URL}/tasks/from-chat", json=req, timeout=60).json()
    task = created["task"]
    task_id = task["id"]
    intent = created.get("intent", {})
    client.post(f"{BASE_URL}/tasks/{task_id}/start", timeout=30)

    done = wait_task_finish(client, task_id)
    result = done.get("result", {}) or {}
    lead_summary = result.get("lead_summary", {}) or {}
    total_leads = int(lead_summary.get("total_leads", len(result.get("leads", []) or [])))
    target_met = bool(lead_summary.get("target_met", total_leads >= case.target_leads))
    return {
        "case": case.name,
        "message": case.message,
        "task_id": task_id,
        "status": done.get("status", "unknown"),
        "intent_keyword": intent.get("keyword"),
        "intent_search_term": intent.get("search_term"),
        "total_leads": total_leads,
        "target_met": target_met,
        "assistant_message": result.get("assistant_message", ""),
        "error": result.get("error", ""),
    }


def main() -> None:
    output: list[dict] = []
    with httpx.Client() as client:
        bind_device(client)
        for idx, case in enumerate(CASES, start=1):
            print(f"[{idx}/{len(CASES)}] running: {case.name}")
            record = run_case(client, case)
            output.append(record)
            print(
                json.dumps(
                    {
                        "case": record["case"],
                        "status": record["status"],
                        "intent_search_term": record["intent_search_term"],
                        "total_leads": record["total_leads"],
                        "target_met": record["target_met"],
                    },
                    ensure_ascii=False,
                )
            )

    passed = sum(1 for x in output if x["status"] == "done" and x["target_met"])
    print(f"REAL_BATCH_DONE passed={passed}/{len(output)}")
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
