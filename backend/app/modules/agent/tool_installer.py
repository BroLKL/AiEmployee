from __future__ import annotations

import re
import subprocess
from pathlib import Path


class ToolInstaller:
    def __init__(self) -> None:
        self.project_root = Path(__file__).resolve().parents[4]
        self.backend_dir = self.project_root / "backend"
        self.frontend_dir = self.project_root / "frontend"
        self.python_exe = self.backend_dir / ".venv" / "Scripts" / "python.exe"

    def install(self, manager: str, package_name: str) -> dict:
        manager = (manager or "").lower().strip()
        package_name = (package_name or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9@/_\.\-\[\]]{1,120}", package_name):
            return {"status": "rejected", "message": "非法包名或工具名"}

        if manager == "pip":
            result = self._run(
                [str(self.python_exe), "-m", "pip", "install", package_name],
                cwd=self.backend_dir,
                manager=manager,
                package_name=package_name,
            )
            verify = self.verify(manager, package_name)
            result.update(verify)
            return result
        if manager == "npm":
            result = self._run(
                ["npm", "install", package_name],
                cwd=self.frontend_dir,
                manager=manager,
                package_name=package_name,
            )
            verify = self.verify(manager, package_name)
            result.update(verify)
            return result
        if manager == "playwright":
            browser = package_name if package_name in {"chromium", "firefox", "webkit"} else "chromium"
            result = self._run(
                [str(self.python_exe), "-m", "playwright", "install", browser],
                cwd=self.backend_dir,
                manager=manager,
                package_name=browser,
            )
            verify = self.verify(manager, browser)
            result.update(verify)
            return result
        return {"status": "rejected", "message": f"暂不支持的安装器: {manager}"}

    def verify(self, manager: str, package_name: str) -> dict:
        manager = (manager or "").lower().strip()
        package_name = (package_name or "").strip()
        if manager == "pip":
            module_name = package_name.split("[", 1)[0].replace("-", "_")
            return self._verify_python_import(module_name)
        if manager == "npm":
            return self._verify_npm_package(package_name)
        if manager == "playwright":
            return self._verify_playwright_browser(package_name)
        return {"verified": False, "verify_message": f"不支持验证: {manager}"}

    def _verify_python_import(self, module_name: str) -> dict:
        try:
            proc = subprocess.run(
                [str(self.python_exe), "-c", f"import {module_name}; print('ok')"],
                cwd=str(self.backend_dir),
                capture_output=True,
                text=True,
                timeout=60,
                encoding="utf-8",
                errors="replace",
            )
        except Exception as exc:
            return {"verified": False, "verify_message": str(exc)}
        return {
            "verified": proc.returncode == 0,
            "verify_message": (proc.stdout or proc.stderr or "").strip()[-500:],
        }

    def _verify_npm_package(self, package_name: str) -> dict:
        try:
            proc = subprocess.run(
                ["npm", "list", package_name, "--depth=0"],
                cwd=str(self.frontend_dir),
                capture_output=True,
                text=True,
                timeout=60,
                encoding="utf-8",
                errors="replace",
            )
        except Exception as exc:
            return {"verified": False, "verify_message": str(exc)}
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {
            "verified": proc.returncode == 0 or package_name in output,
            "verify_message": output[-800:],
        }

    def _verify_playwright_browser(self, browser_name: str) -> dict:
        try:
            proc = subprocess.run(
                [str(self.python_exe), "-m", "playwright", "install", "--dry-run", browser_name],
                cwd=str(self.backend_dir),
                capture_output=True,
                text=True,
                timeout=90,
                encoding="utf-8",
                errors="replace",
            )
        except Exception as exc:
            return {"verified": False, "verify_message": str(exc)}
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {
            "verified": proc.returncode == 0,
            "verify_message": output[-800:],
        }

    @staticmethod
    def _run(command: list[str], cwd: Path, manager: str, package_name: str) -> dict:
        try:
            proc = subprocess.run(
                command,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=300,
                encoding="utf-8",
                errors="replace",
            )
        except Exception as exc:
            return {"status": "failed", "message": str(exc), "manager": manager, "tool_name": package_name}
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {
            "status": "done" if proc.returncode == 0 else "failed",
            "manager": manager,
            "tool_name": package_name,
            "message": output[-3000:],
            "version_hint": "",
            "exit_code": proc.returncode,
        }
