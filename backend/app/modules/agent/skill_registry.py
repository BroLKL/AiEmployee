from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from app.core.models import AgentSessionRecord


SkillMatcher = Callable[[AgentSessionRecord], int]


@dataclass
class SkillDefinition:
    id: str
    name: str
    description: str
    when_to_use: str
    tool_ids: tuple[str, ...] = field(default_factory=tuple)
    output_schema: dict[str, str] = field(default_factory=dict)
    matcher: SkillMatcher | None = None


class SkillRegistry:
    def __init__(self) -> None:
        self._skills: dict[str, SkillDefinition] = {}

    def register(self, skill: SkillDefinition) -> None:
        self._skills[skill.id] = skill

    def get(self, skill_id: str) -> SkillDefinition | None:
        return self._skills.get(skill_id)

    def list_skills(self) -> list[SkillDefinition]:
        return list(self._skills.values())

    def render_prompt(self) -> str:
        lines: list[str] = []
        for index, skill in enumerate(self.list_skills(), start=1):
            lines.append(f"{index}. {skill.id}: {skill.description}。适用时机：{skill.when_to_use}")
        return "\n".join(lines)

    def select_skill(self, session: AgentSessionRecord) -> SkillDefinition | None:
        ranked: list[tuple[int, SkillDefinition]] = []
        for skill in self._skills.values():
            score = skill.matcher(session) if skill.matcher else 0
            ranked.append((score, skill))
        ranked.sort(key=lambda item: item[0], reverse=True)
        if not ranked or ranked[0][0] <= 0:
            return None
        return ranked[0][1]
