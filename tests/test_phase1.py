import asyncio

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.controller import Controller
from app.core.models import Call, Decision, TaskCreate
from app.main import create_app
from app.memory.store import Store
from app.tools.basic import register_basic
from app.tools.registry import Registry


@pytest.fixture
def config(tmp_path):
    return Settings(_env_file=None, api_token="x"*40, data_dir=tmp_path, provider_interval=0)


def test_api_auth_and_health(config):
    with TestClient(create_app(config)) as client:
        assert client.get("/health").status_code == 401
        headers = {"Authorization": "Bearer " + "x"*40}
        assert client.get("/health", headers=headers).json() == {"status": "ok"}
        assert client.get("/ready", headers=headers).status_code == 200
        result = client.post("/tasks", headers=headers, json={"instruction": "Hello"})
        assert result.status_code == 201


async def test_direct_tool_approval_is_durable(config):
    store = Store(config.data_dir / "test.db")
    registry = Registry()
    register_basic(registry, store)
    controller = Controller(config, store, None, registry)
    task = controller.submit("alice", TaskCreate(instruction="Remember", direct=Call(tool="memory", arguments={
        "operation": "set", "key": "name", "value": "Alice"})))
    await controller.run(task)
    assert store.task(task)["state"] == "waiting"
    with pytest.raises(KeyError):
        controller.resolve(task, True, "bob")
    controller.resolve(task, True, "alice")
    await controller.run(task)
    assert store.task(task)["state"] == "completed"
    assert store.recall("alice")[0]["value"] == "Alice"
    assert store.recall("bob") == []
    store.close()


async def test_ai_needs_consent_and_finishes(config):
    class Fake:
        calls = 0

        async def decide(self, messages, task_id):
            self.calls += 1
            return Decision(action="finish", answer="Hello")

    store = Store(config.data_dir / "test.db")
    provider = Fake()
    controller = Controller(config, store, provider, Registry())
    task = controller.submit("alice", TaskCreate(instruction="Hello"))
    await controller.run(task)
    assert provider.calls == 0
    controller.resolve(task, True, "alice")
    await controller.run(task)
    assert provider.calls == 1
    assert store.task(task)["state"] == "completed"
    store.close()


async def test_restart_does_not_replay_running_tool(config):
    store = Store(config.data_dir / "test.db")
    controller = Controller(config, store, None, Registry())
    task = store.create_task("alice", TaskCreate(instruction="send"))
    store.state(task, "running")
    store.execute("INSERT INTO steps(task_id,n,tool,args,state) VALUES (?,1,'send','{}','running')", (task,))
    await controller.start()
    await asyncio.sleep(0)
    assert store.task(task)["state"] == "uncertain"
    await controller.stop()
    store.close()
