import asyncio

import httpx

from app.main import create_app


async def test_full_api_task_approval_and_memory_workflow(config):
    app = create_app(config)
    headers = {"Authorization": "Bearer " + "x"*40}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers) as client:
            created = await client.post("/tasks", json={"instruction": "Save location", "direct": {
                "tool": "memory", "arguments": {"operation": "set", "kind": "preference", "key": "location", "value": "Pune"}}})
            task_id = created.json()["id"]
            async with asyncio.timeout(2):
                while (await client.get("/tasks/" + task_id)).json()["task"]["state"] != "waiting":
                    await asyncio.sleep(0.01)
            detail = (await client.get("/tasks/" + task_id)).json()
            assert detail["approvals"][0]["state"] == "pending"
            assert (await client.post(f"/tasks/{task_id}/approve")).status_code == 200
            async with asyncio.timeout(2):
                while (await client.get("/tasks/" + task_id)).json()["task"]["state"] != "completed":
                    await asyncio.sleep(0.01)
            memories = (await client.get("/memory")).json()
            assert memories[0]["value"] == "Pune"
            await client.put("/memory", json={"operation": "delete", "kind": "preference", "key": "location"})
            assert (await client.get("/memory")).json() == []
            assert (await client.post(f"/tasks/{task_id}/approve")).status_code == 409


async def test_readonly_schedule_preapproval_is_exact(config):
    import json
    import time
    from app.scheduler.service import ScheduleSpec
    app = create_app(config)
    async with app.router.lifespan_context(app):
        s = app.state.service
        schedule_id = s.scheduler.add("admin", ScheduleSpec(instruction="check site", interval_minutes=30,
            direct={"tool": "http_health", "arguments": {"url": "https://example.com/"}}, authorize_read_only=True))
        s.store.execute("UPDATE schedules SET next_run=? WHERE id=?", (time.time()-1, schedule_id))
        await s.scheduler.tick()
        approval = s.store.one("SELECT * FROM approvals")
        assert approval["state"] == "approved"
        assert json.loads(approval["payload"])["arguments"] == {"url": "https://example.com/"}
        s.controller.cancel(approval["task_id"])
