import asyncio

import pytest

from app.core.controller import Controller
from app.core.models import Call, Decision, TaskCreate, ToolResult
from app.memory.store import Store
from app.tools.basic import Empty
from app.tools.registry import Registry, Tool


async def test_private_result_requires_separate_disclosure(config):
    class Provider:
        calls = 0
        async def decide(self, messages, task_id):
            self.calls += 1
            if self.calls == 1:
                return Decision(action="tool", call=Call(tool="private"))
            assert "secret resume" in str(messages)
            return Decision(action="finish", answer="done")
    async def private(ctx, args):
        return ToolResult(data="secret resume", private=True)
    store, registry, provider = Store(config.data_dir / "test.db"), Registry(), Provider()
    registry.register(Tool("private", "test", Empty, private, private=True))
    controller = Controller(config, store, provider, registry)
    task = controller.submit("alice", TaskCreate(instruction="read", allow_ai=True))
    await controller.run(task)
    assert store.task(task)["state"] == "waiting"
    assert provider.calls == 1
    controller.resolve(task, True, "alice")
    await controller.run(task)
    assert store.task(task)["state"] == "completed"
    store.close()


async def test_sensitive_write_not_retried_on_error(config):
    calls = []
    async def write(ctx, args):
        calls.append(1)
        raise TimeoutError("ambiguous remote outcome")
    store, registry = Store(config.data_dir / "test.db"), Registry()
    registry.register(Tool("write", "test", Empty, write, approval=True, mutates=True))
    controller = Controller(config, store, None, registry)
    task = controller.submit("alice", TaskCreate(instruction="write", direct=Call(tool="write")))
    await controller.run(task)
    controller.resolve(task, True)
    await controller.run(task)
    assert store.task(task)["state"] == "uncertain"
    with pytest.raises(ValueError):
        controller.resolve(task, True)
    assert len(calls) == 1
    store.close()


async def test_step_budget_ends_loop(config):
    config.max_steps = 2
    class Provider:
        async def decide(self, *args):
            return Decision(action="tool", call=Call(tool="test"))
    async def read(ctx, args):
        return ToolResult(data="ok")
    store, registry = Store(config.data_dir / "test.db"), Registry()
    registry.register(Tool("test", "test", Empty, read))
    controller = Controller(config, store, Provider(), registry)
    task = controller.submit("alice", TaskCreate(instruction="loop", allow_ai=True))
    await controller.run(task)
    assert store.task(task)["state"] == "failed"
    assert len(store.query("SELECT * FROM steps")) == 2
    store.close()


async def test_dependencies_reject_uncompleted_step(config):
    store, registry = Store(config.data_dir / "test.db"), Registry()
    controller = Controller(config, store, None, registry)
    task = controller.submit("alice", TaskCreate(instruction="bad dependency", direct=Call(
        tool="tools_discover", arguments={"names": ["tools_discover"]}, depends_on=[1])))
    await controller.run(task)
    assert store.task(task)["state"] == "failed"
    store.close()


async def test_cancellation_stops_active_tool(config):
    entered = asyncio.Event()
    async def slow(ctx, args):
        entered.set()
        await asyncio.sleep(60)
    store, registry = Store(config.data_dir / "test.db"), Registry()
    registry.register(Tool("slow", "test", Empty, slow))
    controller = Controller(config, store, None, registry)
    await controller.start()
    task = controller.submit("alice", TaskCreate(instruction="slow", direct=Call(tool="slow")))
    await asyncio.wait_for(entered.wait(), 2)
    controller.cancel(task, "alice")
    await asyncio.sleep(0)
    assert store.task(task)["state"] == "uncertain"
    await controller.stop()
    store.close()
