from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


ToolHandler = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]


@dataclass
class ToolDefinition:
    id: str
    description: str
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    side_effect_level: str = "readonly"
    allowed_agent_types: tuple[str, ...] = ("chat",)
    handler: ToolHandler | None = None


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.id] = tool

    def get(self, tool_id: str) -> ToolDefinition | None:
        return self._tools.get(tool_id)

    def list_tools(self, agent_type: str, tool_ids: tuple[str, ...] | None = None) -> list[ToolDefinition]:
        tools = [tool for tool in self._tools.values() if agent_type in tool.allowed_agent_types]
        if tool_ids:
            allowed = set(tool_ids)
            tools = [tool for tool in tools if tool.id in allowed]
        return tools

    def execute(self, tool_id: str, arguments: dict[str, Any], *, agent_type: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        tool = self.get(tool_id)
        if not tool:
            return {"error": f"未知工具: {tool_id}"}
        if agent_type not in tool.allowed_agent_types:
            return {"error": f"工具 {tool_id} 不允许在 {agent_type} agent 中执行"}
        if not tool.handler:
            return {"error": f"工具 {tool_id} 未实现 handler"}
        return tool.handler(arguments, context or {})

    def render_prompt(self, agent_type: str, tool_ids: tuple[str, ...] | None = None) -> str:
        lines: list[str] = []
        for index, tool in enumerate(self.list_tools(agent_type, tool_ids=tool_ids), start=1):
            lines.append(f"{index}. {tool.id}: {tool.description}")
        return "\n".join(lines)
