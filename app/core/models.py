from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Call(StrictModel):
    tool: str = Field(min_length=1, max_length=80)
    arguments: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[int] = Field(default_factory=list, max_length=50)


class Decision(StrictModel):
    plan: list[str] = Field(default_factory=list, max_length=12)
    action: Literal["tool", "finish"]
    call: Call | None = None
    answer: str = Field(default="", max_length=16000)


class TaskCreate(StrictModel):
    instruction: str = Field(min_length=1, max_length=12000)
    allow_ai: bool = False
    direct: Call | None = None


class Context(StrictModel):
    task_id: str
    owner: str
    step: int


class ToolResult(StrictModel):
    data: Any
    private: bool = False
    verified: bool = True
