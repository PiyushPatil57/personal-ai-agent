from typing import Literal

from pydantic import Field

from app.core.models import StrictModel, ToolResult
from app.tools.registry import Tool


class MemoryArgs(StrictModel):
    operation: Literal["view", "set", "delete"] = "view"
    kind: Literal["profile", "preference", "long_term", "goal", "conversation"] = "long_term"
    key: str = Field(default="", max_length=100)
    value: str = Field(default="", max_length=8000)
    query: str = Field(default="", max_length=200)


class Empty(StrictModel):
    pass


class ReportArgs(StrictModel):
    days: int = Field(default=1, ge=1, le=365)


class FileRead(StrictModel):
    filename: str = Field(max_length=121)


def register_files(registry, files):
    async def read(ctx, args):
        text = files.read(ctx.owner, args.filename).decode("utf-8")
        return ToolResult(data={"filename": args.filename, "text": text[:20000],
                                "truncated": len(text) > 20000, "untrusted": True}, private=True)
    registry.register(Tool("file_read", "Read an uploaded UTF-8 text file scoped to this user.", FileRead, read, private=True))


def register_basic(registry, store):
    async def memory(ctx, args):
        if args.operation == "view":
            return ToolResult(data=store.recall(ctx.owner, args.query), private=True)
        if not args.key:
            raise ValueError("Memory key required")
        if args.operation == "set":
            store.remember(ctx.owner, args.kind, args.key, args.value)
        else:
            store.execute("DELETE FROM memory WHERE owner=? AND kind=? AND key=?",
                          (ctx.owner, args.kind, args.key))
        return ToolResult(data={"operation": args.operation, "key": args.key}, private=True)

    async def report(ctx, args):
        import time
        since = time.time() - args.days * 86400
        return ToolResult(data={
            "tasks": store.query("SELECT id,state,result,created FROM tasks WHERE owner=? AND created>=? "
                                 "ORDER BY created DESC LIMIT 100", (ctx.owner, since)),
            "applications": store.query("SELECT * FROM applications WHERE owner=? AND updated>=? "
                                        "ORDER BY updated DESC LIMIT 100", (ctx.owner, since))}, private=True)

    registry.register(Tool("memory", "View, set or delete scoped personal memories.", MemoryArgs, memory,
                           approval=True, mutates=True, private=True))
    registry.register(Tool("activity_report", "Daily or weekly task and application report.", ReportArgs,
                           report, private=True))
