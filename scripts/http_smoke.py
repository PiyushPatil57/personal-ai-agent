"""Launch a temporary real Uvicorn process and test the authenticated loopback API."""
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psutil


def main():
    root = Path(__file__).resolve().parents[1]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="agent-http-smoke-") as temporary:
        token = secrets.token_urlsafe(32)
        env = os.environ.copy()
        env.update(API_TOKEN=token, DATA_DIR=temporary, TELEGRAM_TOKEN="", GOOGLE_ENABLED="false",
                   GROQ_KEY="", GEMINI_KEY="", OPENROUTER_KEY="", BRAVE_KEY="", DOCKER_ENABLED="false")
        process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
            "--port", str(port), "--workers", "1", "--no-access-log"], cwd=root, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=2, trust_env=False) as client:
                deadline = time.monotonic() + 15
                while True:
                    try:
                        if client.get("/health").status_code == 401:
                            break
                    except httpx.HTTPError:
                        pass
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("Server did not become reachable")
                    time.sleep(0.1)
                client.headers["Authorization"] = "Bearer " + token
                assert client.get("/ready").status_code == 200
                created = client.post("/tasks", json={"instruction": "Local resource check", "direct": {
                    "tool": "system_resources", "arguments": {}}})
                assert created.status_code == 201
                task_id = created.json()["id"]
                deadline = time.monotonic() + 5
                while True:
                    state = client.get("/tasks/" + task_id).json()["task"]["state"]
                    if state == "completed":
                        break
                    if state in {"failed", "uncertain"} or time.monotonic() > deadline:
                        raise RuntimeError("HTTP task failed")
                    time.sleep(0.05)
                print(json.dumps({"http_auth": "passed", "ready": True, "task_state": state}))
        finally:
            children = psutil.Process(process.pid).children(recursive=True) if process.poll() is None else []
            for child in children:
                child.terminate()
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            _, alive = psutil.wait_procs(children, timeout=5)
            for child in alive:
                child.kill()
            psutil.wait_procs(alive, timeout=5)


if __name__ == "__main__":
    main()
