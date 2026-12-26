from dataclasses import dataclass
from typing import Awaitable, Callable

from pydantic import BaseModel

from app.core.models import Context, ToolResult
from app.core.models import StrictModel
from pydantic import Field


class DiscoverArgs(StrictModel):
    names: list[str] = Field(min_length=1, max_length=6)


@dataclass
class Tool:
    name: str
    description: str
    schema: type[BaseModel]
    run: Callable[[Context, BaseModel], Awaitable[ToolResult]]
    approval: bool = False
    mutates: bool = False
    private: bool = False


class Registry:
    def __init__(self):
        self.tools: dict[str, Tool] = {}
        async def discover(ctx, args):
            return ToolResult(data=[{"name": self.get(name).name,
                                     "arguments": self.get(name).schema.model_json_schema()} for name in args.names])
        self.register(Tool("tools_discover", "Get exact argument schemas for up to six tools before calling them.",
                           DiscoverArgs, discover))

    def register(self, tool):
        if tool.name in self.tools:
            raise ValueError("Duplicate tool name")
        if tool.mutates and not tool.approval:
            raise ValueError("Mutating tools require approval")
        self.tools[tool.name] = tool

    def get(self, name):
        if name not in self.tools:
            raise ValueError("Tool unavailable or not configured")
        return self.tools[name]

    def catalog(self):
        return [{"name": t.name, "description": t.description, "approval": t.approval,
                 **({"arguments": t.schema.model_json_schema()} if t.name == "tools_discover" else {})}
                for t in self.tools.values()]
