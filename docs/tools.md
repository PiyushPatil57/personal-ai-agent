# Extending tools and migrations

Tools are small async functions taking `Context` and a Pydantic argument model,
returning `ToolResult`. `Context.owner` is provided by the controller and cannot
be overridden by model arguments. Use `StrictModel` so extra fields are rejected.

Working pattern (the built-in `system_resources` tool follows this approach):

```python
from app.core.models import StrictModel, ToolResult
from app.tools.registry import Tool

class AddArgs(StrictModel):
    a: int
    b: int

async def add(ctx, args):
    return ToolResult(data={"sum": args.a + args.b})

def register_math(registry):
    registry.register(Tool("integer_add", "Add two integers locally.", AddArgs, add))
```

Call your registration function in `app/main.py`. Every tool has a unique name.
`tools_discover` returns exact argument schemas on demand, keeping initial prompts
small. Descriptions should state capabilities and limits without instructions to
ignore approval rules. Dependencies name successful prior step numbers; calls run
sequentially. A failed dependency cannot be executed by declaring it successful.

For external mutations, set both `approval=True` and `mutates=True`. The registry
rejects mutating tools without approval. Read-only network requests with
user/model-controlled destinations or queries should also set `approval=True`
because queries can disclose private data. Mark personal responses `private=True`
both in the registration and returned result. Private output requires separate
AI disclosure consent when a model needs to consume it.

Validate outcomes before returning `verified=True` (the default). An HTTP 200
alone may not establish the action you intended. Read back IDs/state as Google
tools do. Never automatically retry an uncertain external write. Use deterministic
idempotency keys where the API supports them and persist receipts immediately.

Use `service.files` for user uploads. Never accept arbitrary absolute paths. Use
`service.web` for public URL fetches; do not replace it with unrestricted HTTPX
calls for model-controlled URLs. Official integration hosts and fixed route
templates may use the shared HTTPX client. Never register arbitrary shell/SSH,
filesystem or Python execution. CPU-heavy parsing belongs in a bounded subprocess.

Store new durable state in SQLite. Add a transaction guarded by `PRAGMA
user_version` in `Store.migrate`, increment the schema version, and add a test
opening an old-version database and checking preserved records. Do not edit an
already-deployed migration in place. This initial repository contains schema 1.

Add meaningful tests for permission handling, private data, ownership, invalid
inputs and verified results. External API tests should use `httpx.MockTransport`.
Live account tests require separately supplied credentials and explicit awareness
of external side effects. Do not label mock results as live integration evidence.

## Research tools

- `web_search`: `{query, limit}`; configurable DDGS/Brave/Wikipedia priority.
- `greenhouse_jobs`, `lever_jobs`: `{board, query?, location?, limit?}`; a strict
  public board identifier, optional literal filters, at most ten returned rows.
- `remotive_jobs`: `{query?, location?, limit?}`; filters a cached public feed.
- `job_search`: existing `{query?, limit?}` schema; configured employer feeds,
  Remotive, then unverified general web leads. Preferences remain in its output.

All require external-request approval, including cache hits. The approval covers
configured fallback providers; do not put private material into a query without
review. Job tools do not submit applications or change application tracking.
See [research](research.md) for result schema, caching and verification semantics.
