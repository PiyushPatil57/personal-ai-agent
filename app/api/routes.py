import hmac
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from app.core.models import StrictModel, TaskCreate
from app.scheduler.service import ScheduleSpec
from app.tools.basic import MemoryArgs


class StopRequest(StrictModel):
    stopped: bool


class GrantRequest(StrictModel):
    recipient: str = Field(pattern=r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$", max_length=254)
    uses: int = Field(ge=1, le=20)
    hours: int = Field(ge=1, le=168)


def make_router():
    router = APIRouter()
    bearer = HTTPBearer(auto_error=False)

    def service(request: Request):
        return request.app.state.service

    def authenticate(request: Request, credential: HTTPAuthorizationCredentials | None = Depends(bearer)):
        expected = request.app.state.service.settings.api_token.get_secret_value()
        if credential is None or not hmac.compare_digest(credential.credentials, expected):
            raise HTTPException(401, "Authentication required")

    secure = [Depends(authenticate)]

    @router.get("/health", dependencies=secure)
    async def health():
        return {"status": "ok"}

    @router.get("/ready", dependencies=secure)
    async def ready(s=Depends(service)):
        s.store.one("SELECT 1")
        if not s.controller.worker or s.controller.worker.done():
            raise HTTPException(503, "Worker unavailable")
        return {"ready": True}

    @router.get("/status", dependencies=secure)
    async def status(s=Depends(service)):
        return {"stopped": s.store.setting("emergency_stop", False), "providers": s.providers.configured(),
                "tools": list(s.registry.tools), "tasks": s.store.query("SELECT state,count(*) n FROM tasks GROUP BY state")}

    @router.get("/tasks", dependencies=secure)
    async def tasks(s=Depends(service)):
        return s.store.query("SELECT * FROM tasks ORDER BY created DESC LIMIT 100")

    @router.get("/tasks/{task_id}", dependencies=secure)
    async def task(task_id: str, s=Depends(service)):
        try:
            return {"task": s.store.task(task_id), "steps": s.store.query("SELECT * FROM steps WHERE task_id=?", (task_id,)),
                    "approvals": s.store.query("SELECT * FROM approvals WHERE task_id=?", (task_id,))}
        except KeyError:
            raise HTTPException(404, "Task not found") from None

    @router.post("/tasks", dependencies=secure, status_code=201)
    async def create(body: TaskCreate, s=Depends(service)):
        try:
            return {"id": s.controller.submit("admin", body)}
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    @router.post("/tasks/{task_id}/cancel", dependencies=secure)
    async def cancel(task_id: str, s=Depends(service)):
        try:
            s.controller.cancel(task_id)
            return {"state": s.store.task(task_id)["state"]}
        except KeyError:
            raise HTTPException(404, "Task not found") from None

    def resolve(task_id, approved, s):
        try:
            s.controller.resolve(task_id, approved)
            return {"state": s.store.task(task_id)["state"]}
        except KeyError:
            raise HTTPException(404, "Task not found") from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    @router.post("/tasks/{task_id}/approve", dependencies=secure)
    async def approve(task_id: str, s=Depends(service)):
        return resolve(task_id, True, s)

    @router.post("/tasks/{task_id}/reject", dependencies=secure)
    async def reject(task_id: str, s=Depends(service)):
        return resolve(task_id, False, s)

    @router.get("/usage", dependencies=secure)
    async def usage(s=Depends(service)):
        return s.store.query("SELECT * FROM usage ORDER BY day DESC LIMIT 90")

    @router.get("/metrics", dependencies=secure, response_class=PlainTextResponse)
    async def metrics(s=Depends(service)):
        lines = ["# TYPE agent_tasks gauge"]
        for row in s.store.query("SELECT state,count(*) n FROM tasks GROUP BY state"):
            lines.append(f'agent_tasks{{state="{row["state"]}"}} {row["n"]}')
        lines += ["# TYPE agent_emergency_stop gauge",
                  f"agent_emergency_stop {int(s.store.setting('emergency_stop', False))}"]
        return "\n".join(lines) + "\n"

    @router.post("/stop", dependencies=secure)
    async def stop(body: StopRequest, s=Depends(service)):
        s.store.set_setting("emergency_stop", body.stopped)
        if body.stopped and s.controller.active_id:
            s.controller.cancel(s.controller.active_id)
        s.controller.wakeup.set()
        s.store.audit("admin", "emergency_stop", {"stopped": body.stopped})
        return {"stopped": body.stopped}

    @router.get("/schedules", dependencies=secure)
    async def schedules(s=Depends(service)):
        return s.store.query("SELECT * FROM schedules")

    @router.post("/schedules", dependencies=secure, status_code=201)
    async def schedule(body: ScheduleSpec, s=Depends(service)):
        try:
            return {"id": s.scheduler.add("admin", body)}
        except ValueError:
            raise HTTPException(422, "Invalid direct tool or arguments") from None

    @router.delete("/schedules/{schedule_id}", dependencies=secure)
    async def delete_schedule(schedule_id: str, s=Depends(service)):
        s.store.execute("DELETE FROM schedules WHERE id=?", (schedule_id,))
        return {"deleted": schedule_id}

    @router.post("/grants", dependencies=secure, status_code=201)
    async def grant(body: GrantRequest, s=Depends(service)):
        grant_id = uuid.uuid4().hex
        s.store.execute("INSERT INTO grants VALUES (?,?,?,?,?)",
                       (grant_id, "admin", body.recipient, time.time()+body.hours*3600, body.uses))
        s.store.audit("admin", "grant_created", {"grant": grant_id})
        return {"id": grant_id}

    @router.delete("/grants/{grant_id}", dependencies=secure)
    async def revoke(grant_id: str, s=Depends(service)):
        s.store.execute("DELETE FROM grants WHERE id=?", (grant_id,))
        return {"revoked": grant_id}

    @router.get("/memory", dependencies=secure)
    async def memories(query: str = "", s=Depends(service)):
        return s.store.recall("admin", query, 50)

    @router.put("/memory", dependencies=secure)
    async def memory_edit(body: MemoryArgs, s=Depends(service)):
        from app.core.models import Context
        tool = s.registry.get("memory")
        return (await tool.run(Context(owner="admin", task_id="manual", step=0), body)).model_dump()

    @router.post("/files/{name}", dependencies=secure, status_code=201)
    async def upload(name: str, request: Request, s=Depends(service)):
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > s.settings.max_upload_bytes:
                raise HTTPException(413, "Upload too large")
        try:
            return {"name": s.files.write("admin", name, bytes(body))}
        except (ValueError, FileExistsError):
            raise HTTPException(400, "Invalid filename or file already exists") from None

    return router
