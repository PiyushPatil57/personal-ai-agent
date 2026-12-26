"""Local lifespan/resource smoke test; --network additionally reads example.com."""
import argparse
import asyncio
import json
import secrets
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil

from app.config import Settings
from app.core.models import Call, TaskCreate
from app.main import create_app


async def smoke(network):
    with tempfile.TemporaryDirectory(prefix="agent-smoke-") as root:
        config = Settings(_env_file=None, api_token=secrets.token_urlsafe(32), data_dir=Path(root))
        app = create_app(config)
        async with app.router.lifespan_context(app):
            s = app.state.service
            task = s.controller.submit("admin", TaskCreate(instruction="Local resource smoke test", direct=Call(
                tool="system_resources")))
            async with asyncio.timeout(5):
                while s.store.task(task)["state"] not in {"completed", "failed", "uncertain"}:
                    await asyncio.sleep(0.05)
            assert s.store.task(task)["state"] == "completed"
            process = psutil.Process()
            cpu_start = sum(process.cpu_times()[:2])
            started = time.monotonic()
            await asyncio.sleep(2)
            cpu_percent = 100*(sum(process.cpu_times()[:2])-cpu_start)/(time.monotonic()-started)
            output = {"local_task": "completed", "registered_tools": len(s.registry.tools),
                      "idle_rss_mb": round(process.memory_info().rss/1024**2, 2),
                      "idle_cpu_percent_single_core": round(cpu_percent, 2)}
            if network:
                page = await s.research.page("https://example.com/")
                output["public_network"] = {"status": page["status"], "url": page["url"], "title": page["title"]}
            print(json.dumps(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--network", action="store_true")
    asyncio.run(smoke(parser.parse_args().network))
