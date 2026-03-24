from __future__ import annotations

import subprocess
import time
from pathlib import Path

from app.core.config import get_settings
from app.modules.device.app_templates import get_template_steps


class AdbController:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.adb_path = self.settings.adb_path

    def _run(self, args: list[str]) -> str:
        proc = subprocess.run(
            [self.adb_path, *args],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "adb command failed")
        return proc.stdout.strip()

    def list_devices(self) -> list[str]:
        output = self._run(["devices"])
        devices: list[str] = []
        for line in output.splitlines():
            if "\tdevice" in line:
                devices.append(line.split("\t")[0].strip())
        return devices

    def screenshot(self, device_id: str) -> str:
        ts = int(time.time() * 1000)
        save_path = (self.settings.runtime_dir / "screenshots" / f"{device_id}_{ts}.png").resolve()
        with open(save_path, "wb") as fh:
            proc = subprocess.run(
                [self.adb_path, "-s", device_id, "exec-out", "screencap", "-p"],
                check=False,
                capture_output=True,
            )
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.decode("utf-8", errors="ignore"))
            fh.write(proc.stdout)
        return str(save_path)

    def tap(self, device_id: str, x: int, y: int) -> None:
        self._run(["-s", device_id, "shell", "input", "tap", str(x), str(y)])

    def input_text(self, device_id: str, text: str) -> None:
        safe_text = text.replace(" ", "%s")
        self._run(["-s", device_id, "shell", "input", "text", safe_text])

    def swipe(self, device_id: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self._run(
            [
                "-s",
                device_id,
                "shell",
                "input",
                "swipe",
                str(x1),
                str(y1),
                str(x2),
                str(y2),
                str(duration_ms),
            ]
        )

    def start_app_template(self, device_id: str, target_app: str) -> None:
        package = {
            "xiaohongshu": "com.xingin.xhs",
        }.get(target_app.lower())
        if package:
            self._run(["-s", device_id, "shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"])
        for step in get_template_steps(target_app):
            if step.action == "tap" and step.x is not None and step.y is not None:
                self.tap(device_id, step.x, step.y)
            elif step.action == "input" and step.text:
                self.input_text(device_id, step.text)
            elif step.action == "swipe":
                self.swipe(
                    device_id,
                    step.x or 500,
                    step.y or 1400,
                    step.x2 or 500,
                    step.y2 or 600,
                    step.duration_ms,
                )


class MockAndroidController:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.mock_index: dict[str, int] = {}
        self.mock_lines = [
            "用户A: 想了解价格",
            "用户B: 可以私信我吗",
            "用户C: 这个产品有试用吗",
            "用户D: 请问怎么联系",
        ]

    def list_devices(self) -> list[str]:
        return ["mock-android-001"]

    def screenshot(self, device_id: str) -> str:
        ts = int(time.time() * 1000)
        idx = self.mock_index.get(device_id, 0)
        self.mock_index[device_id] = idx + 1
        save_path = (self.settings.runtime_dir / "screenshots" / f"{device_id}_{ts}.txt").resolve()
        Path(save_path).write_text(
            "\n".join(
                [
                    "XHS Mock Screen",
                    f"Step={idx}",
                    "评论区",
                    self.mock_lines[idx % len(self.mock_lines)],
                    self.mock_lines[(idx + 1) % len(self.mock_lines)],
                ]
            ),
            encoding="utf-8",
        )
        return str(save_path)

    def tap(self, device_id: str, x: int, y: int) -> None:
        return None

    def input_text(self, device_id: str, text: str) -> None:
        return None

    def swipe(self, device_id: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        return None

    def start_app_template(self, device_id: str, target_app: str) -> None:
        return None
