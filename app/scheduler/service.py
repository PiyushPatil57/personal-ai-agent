import json
import time
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from pydantic import Field, model_validator

from app.core.models import StrictModel, TaskCreate, ToolResult
from app.tools.registry import Tool


class ScheduleSpec(StrictModel):
    instruction: str = Field(min_length=1, max_length=12000)
    cron: str | None = None
    interval_minutes: int | None = Field(default=None, ge=1, le=525600)
    timezone: str = "Asia/Kolkata"
    allow_ai: bool = False
    direct: dict | None = None
    authorize_read_only: bool = False

    @model_validator(mode="after")
    def validate_trigger(self):
        ZoneInfo(self.timezone)
        if (self.cron is None) == (self.interval_minutes is None):
            raise ValueError("Supply exactly one of cron or interval_minutes")
        if self.cron:
            CronTrigger.from_crontab(self.cron, timezone=self.timezone)
        TaskCreate(instruction=self.instruction, allow_ai=self.allow_ai, direct=self.direct)
        if self.authorize_read_only and (not self.direct or self.direct.get("tool") not in {
            "http_health", "dns_check", "tls_expiry", "system_resources", "activity_report"}):
            raise ValueError("Recurring read authorization requires a supported fixed monitoring/report call")
        return self

    def next(self, now):
        if self.interval_minutes:
            return now + self.interval_minutes * 60
        result = CronTrigger.from_crontab(self.cron, timezone=self.timezone).get_next_fire_time(
            None, datetime.fromtimestamp(now + 1, timezone.utc))
        if result is None:
            raise ValueError("Schedule has no future occurrence")
        return result.timestamp()


class Scheduler:
    def __init__(self, settings, store, controller):
        self.settings, self.store, self.controller = settings, store, controller
        self.scheduler = AsyncIOScheduler(timezone=settings.timezone)

    def add(self, owner, spec):
        if spec.direct:
            call = TaskCreate(instruction=spec.instruction, direct=spec.direct).direct
            tool = self.controller.registry.get(call.tool)
            tool.schema.model_validate(call.arguments)
        schedule_id = uuid.uuid4().hex
        self.store.execute("INSERT INTO schedules(id,owner,spec,next_run) VALUES (?,?,?,?)",
                           (schedule_id, owner, spec.model_dump_json(), spec.next(time.time())))
        self.store.audit(owner, "schedule_created", {"schedule": schedule_id})
        return schedule_id

    def start(self):
        self.scheduler.add_job(self.tick, "interval", seconds=15, max_instances=1, coalesce=True,
                               misfire_grace_time=60)
        self.scheduler.start()

    def stop(self):
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    async def tick(self):
        if self.store.setting("emergency_stop", False):
            return
        now = time.time()
        for row in self.store.query("SELECT * FROM schedules WHERE enabled=1 AND next_run<=?", (now,)):
            spec = ScheduleSpec.model_validate_json(row["spec"])
            active = self.store.one("SELECT id FROM tasks WHERE run_key LIKE ? "
                                    "AND state IN ('queued','running','waiting')", (row["id"] + ":%",))
            if active:
                self.store.execute("UPDATE schedules SET next_run=? WHERE id=?", (spec.next(now), row["id"]))
                continue
            request = TaskCreate(instruction=spec.instruction, allow_ai=spec.allow_ai, direct=spec.direct)
            run_key = row["id"] + ":" + str(int(row["next_run"]))
            # Single process, no await between durable insertion and advancement. Unique run_key
            # handles a crash between these two commits without duplicating the occurrence.
            existing = self.store.one("SELECT id FROM tasks WHERE run_key=?", (run_key,))
            if not existing:
                try:
                    task_id = self.controller.submit(row["owner"], request, run_key)
                    if spec.authorize_read_only:
                        from app.memory.store import dumps
                        tool = self.controller.registry.get(request.direct.tool)
                        arguments = tool.schema.model_validate(request.direct.arguments).model_dump(mode="json")
                        self.store.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?)", (uuid.uuid4().hex,
                            task_id, "tool", dumps({"step": 1, "tool": tool.name, "arguments": arguments}),
                            "approved", now))
                except ValueError:
                    continue
            self.store.execute("UPDATE schedules SET next_run=? WHERE id=?", (spec.next(now), row["id"]))


def register_schedules(registry, service):
    async def create(ctx, spec):
        return ToolResult(data={"schedule_id": service.add(ctx.owner, spec), "spec": json.loads(spec.model_dump_json())},
                          private=True)
    registry.register(Tool("schedule_create", "Create recurring task; cron is five fields in named timezone. "
                           "Allow_ai explicitly authorizes sending the scheduled instruction to AI providers.",
                           ScheduleSpec, create, approval=True, mutates=True, private=True))
