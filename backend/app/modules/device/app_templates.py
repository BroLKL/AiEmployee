from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TemplateStep:
    action: str
    x: int | None = None
    y: int | None = None
    x2: int | None = None
    y2: int | None = None
    text: str | None = None
    duration_ms: int = 300


TEMPLATES: dict[str, list[TemplateStep]] = {
    "xiaohongshu": [
        TemplateStep(action="tap", x=940, y=2200),  # search tab
        TemplateStep(action="tap", x=540, y=220),   # search input
        TemplateStep(action="input", text="销售线索"),
        TemplateStep(action="swipe", x=540, y=1800, x2=540, y2=600, duration_ms=450),
    ]
}


def get_template_steps(target_app: str) -> list[TemplateStep]:
    return TEMPLATES.get(target_app.lower(), [])
