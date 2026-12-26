import time

import pytest

from app.core.controller import Controller
from app.memory.store import Store
from app.scheduler.service import ScheduleSpec, Scheduler
from app.tools.registry import Registry


async def test_schedule_persistence_coalescing_and_overlap(config):
    store = Store(config.data_dir / "test.db")
    controller = Controller(config, store, None, Registry())
    scheduler = Scheduler(config, store, controller)
    schedule_id = scheduler.add("alice", ScheduleSpec(instruction="report", interval_minutes=30))
    store.execute("UPDATE schedules SET next_run=? WHERE id=?", (time.time()-90000, schedule_id))
    await scheduler.tick()
    await scheduler.tick()
    assert len(store.query("SELECT * FROM tasks")) == 1
    store.execute("UPDATE schedules SET next_run=? WHERE id=?", (time.time()-10, schedule_id))
    await scheduler.tick()
    assert len(store.query("SELECT * FROM tasks")) == 1
    store.close()
    store = Store(config.data_dir / "test.db")
    assert len(store.query("SELECT * FROM schedules")) == 1
    store.close()


def test_timezone_and_invalid_triggers():
    from datetime import datetime, timezone
    spec = ScheduleSpec(instruction="daily", cron="0 8 * * *", timezone="Asia/Kolkata")
    now = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc).timestamp()
    assert datetime.fromtimestamp(spec.next(now), timezone.utc).hour == 2
    assert datetime.fromtimestamp(spec.next(now), timezone.utc).minute == 30
    with pytest.raises(ValueError):
        ScheduleSpec(instruction="bad", cron="* * * * *", interval_minutes=1)
    with pytest.raises(ValueError):
        ScheduleSpec(instruction="bad", interval_minutes=1, authorize_read_only=True,
                     direct={"tool": "gmail_send", "arguments": {}})
