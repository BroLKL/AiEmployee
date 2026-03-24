from __future__ import annotations

import time

from app.core.config import get_settings
class WindowsController:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.device_id = "windows-local-001"

    def list_devices(self) -> list[str]:
        return [self.device_id]

    def screenshot(self, device_id: str) -> str:
        if device_id != self.device_id:
            raise RuntimeError(f"未知Windows设备: {device_id}")
        ts = int(time.time() * 1000)
        save_path = (self.settings.runtime_dir / "screenshots" / f"{device_id}_{ts}.png").resolve()
        try:
            import mss
            import mss.tools
        except ImportError as exc:
            raise RuntimeError("缺少依赖 mss，请先安装 requirements.txt") from exc

        with mss.mss() as sct:
            monitor = sct.monitors[1]
            shot = sct.grab(monitor)
            mss.tools.to_png(shot.rgb, shot.size, output=str(save_path))
        return str(save_path)

    def tap(self, device_id: str, x: int, y: int) -> None:
        self._validate_device(device_id)
        gui = self._gui()
        gui.click(x=x, y=y)

    def move(self, device_id: str, x: int, y: int) -> None:
        self._validate_device(device_id)
        gui = self._gui()
        gui.moveTo(x=x, y=y, duration=0.2)

    def input_text(self, device_id: str, text: str) -> None:
        self._validate_device(device_id)
        gui = self._gui()
        gui.write(text, interval=0.02)

    def swipe(self, device_id: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self._validate_device(device_id)
        gui = self._gui()
        duration = max(duration_ms, 100) / 1000
        gui.moveTo(x1, y1)
        gui.dragTo(x2, y2, duration=duration, button="left")
        # 补充滚轮滚动，提升评论区滚动稳定性
        delta = y2 - y1
        if abs(delta) > 100:
            gui.scroll(int(-delta / 4))

    def start_app_template(self, device_id: str, target_app: str) -> None:
        self._validate_device(device_id)
        # Windows端先不执行预定义模板，避免误触桌面应用。
        return None

    def get_pointer(self, device_id: str) -> dict:
        self._validate_device(device_id)
        gui = self._gui()
        x, y = gui.position()
        w, h = gui.size()
        return {"x": int(x), "y": int(y), "screen_w": int(w), "screen_h": int(h)}

    def _validate_device(self, device_id: str) -> None:
        if device_id != self.device_id:
            raise RuntimeError(f"未知Windows设备: {device_id}")

    @staticmethod
    def _gui():
        try:
            import pyautogui
        except ImportError as exc:
            raise RuntimeError("缺少依赖 pyautogui，请先安装 requirements.txt") from exc
        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.15
        return pyautogui
