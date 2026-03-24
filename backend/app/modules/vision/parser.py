from __future__ import annotations

from pathlib import Path

from PIL import Image
import pytesseract

from app.core.models import ScreenObservation, UIElement


class ScreenParser:
    def parse(self, screenshot_path: str) -> ScreenObservation:
        path = Path(screenshot_path)
        if path.suffix.lower() == ".txt":
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            elements = self._build_fallback_elements(lines)
            return ScreenObservation(screenshot_path=screenshot_path, ocr_lines=lines, elements=elements)

        try:
            text = pytesseract.image_to_string(Image.open(path), lang="chi_sim+eng")
            lines = [line.strip() for line in text.splitlines() if line.strip()]
        except Exception:
            lines = []
        elements = self._build_fallback_elements(lines)
        return ScreenObservation(screenshot_path=screenshot_path, ocr_lines=lines, elements=elements)

    def _build_fallback_elements(self, lines: list[str]) -> list[UIElement]:
        elements: list[UIElement] = []
        y = 240
        for line in lines[:8]:
            elements.append(UIElement(text=line[:32], x1=80, y1=y, x2=1000, y2=y + 80, clickable=True))
            y += 120
        if not elements:
            elements = [
                UIElement(text="评论区", x1=100, y1=300, x2=950, y2=380, clickable=True),
                UIElement(text="展开更多评论", x1=100, y1=900, x2=950, y2=980, clickable=True),
            ]
        return elements
