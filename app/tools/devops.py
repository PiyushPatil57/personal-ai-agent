import asyncio
import json
import re
import ssl
from datetime import datetime, timezone
from pathlib import Path

import psutil
from pydantic import Field

from app.core.models import StrictModel, ToolResult
from app.security.network import public_addresses
from app.tools.basic import Empty
from app.tools.registry import Tool
from app.tools.research import PageArgs


class HostArgs(StrictModel):
    hostname: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")


class ContainerArgs(StrictModel):
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}$")


class LogArgs(StrictModel):
    filename: str = Field(max_length=200)
    lines: int = Field(default=100, ge=1, le=500)


class GithubArgs(StrictModel):
    owner: str = Field(pattern=r"^[A-Za-z0-9-]{1,100}$")
    repo: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")


def register_devops(registry, service):
    async def resources(ctx, args):
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(str(service.settings.data_dir.resolve()))
        return ToolResult(data={"cpu_percent": psutil.cpu_percent(interval=None),
            "ram_total": memory.total, "ram_available": memory.available, "ram_percent": memory.percent,
            "disk_total": disk.total, "disk_free": disk.free,
            "process_rss": psutil.Process().memory_info().rss,
            "note": "CPU is sampled since last call; first sample may be zero"}, private=True)

    async def health(ctx, args):
        url, status, _, _ = await service.web.raw(args.url, max_bytes=256000)
        return ToolResult(data={"url": url, "http_status": status, "reachable": 200 <= status < 400})

    async def dns(ctx, args):
        return ToolResult(data={"hostname": args.hostname, "addresses": await public_addresses(args.hostname, 443)})

    async def certificate(ctx, args):
        addresses = await public_addresses(args.hostname, 443)
        context = ssl.create_default_context()
        reader, writer = await asyncio.wait_for(asyncio.open_connection(addresses[0], 443,
            ssl=context, server_hostname=args.hostname, ssl_handshake_timeout=10), timeout=15)
        try:
            cert = writer.get_extra_info("ssl_object").getpeercert()
            expiry = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), timezone.utc)
            return ToolResult(data={"hostname": args.hostname, "expires": expiry.isoformat(),
                                   "days_left": (expiry-datetime.now(timezone.utc)).days})
        finally:
            writer.close()
            await writer.wait_closed()

    async def logs(ctx, args):
        if args.filename not in service.settings.log_files:
            raise ValueError("Log file is not explicitly allowlisted")
        source = Path(args.filename)
        target = source.resolve(strict=True)
        if source.is_symlink() or not target.is_file():
            raise ValueError("Invalid log path")
        with target.open("rb") as file:
            file.seek(max(0, target.stat().st_size-100000))
            text = file.read(100000).decode("utf-8", "replace")
        lines = text.splitlines()[-args.lines:]
        # Return counts, not potentially secret log contents.
        counts = {level: sum(bool(re.search(r"\b"+level+r"\b", line, re.I)) for line in lines)
                  for level in ("error", "warning", "critical", "timeout", "failed")}
        return ToolResult(data={"file": args.filename, "lines_analyzed": len(lines), "counts": counts}, private=True)

    async def github(ctx, args):
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if service.settings.github_token.get_secret_value():
            headers["Authorization"] = "Bearer " + service.settings.github_token.get_secret_value()
        result = await service.client.get(f"https://api.github.com/repos/{args.owner}/{args.repo}/actions/runs",
                                           params={"per_page": 10}, headers=headers, timeout=20)
        result.raise_for_status()
        runs = [{k: run.get(k) for k in ("id", "name", "status", "conclusion", "html_url", "created_at")}
                for run in result.json()["workflow_runs"]]
        return ToolResult(data={"runs": runs}, private=bool(service.settings.github_token.get_secret_value()))

    async def docker(ctx, args, restart=False):
        if args.name not in service.settings.docker_containers:
            raise ValueError("Container is not allowlisted")
        async def run(*arguments):
            proc = await asyncio.create_subprocess_exec("docker", *arguments, stdout=asyncio.subprocess.PIPE,
                                                        stderr=asyncio.subprocess.DEVNULL)
            try:
                async with asyncio.timeout(15):
                    output, _ = await proc.communicate()
            except BaseException:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
                raise
            if proc.returncode or len(output) > 20000:
                raise ValueError("Docker command failed")
            return output
        if restart:
            await run("restart", "--time", "10", args.name)
        data = json.loads(await run("inspect", "--format", "{{json .State}}", args.name))
        if restart and not data.get("Running"):
            raise ValueError("Container did not reach running state")
        # Environment variables and full inspect output are deliberately never requested.
        return ToolResult(data={k: data.get(k) for k in ("Status", "Running", "ExitCode", "StartedAt", "FinishedAt")}
            | {"health": data.get("Health", {}).get("Status", "not configured")}, private=True)

    async def restart(ctx, args):
        return await docker(ctx, args, restart=True)

    registry.register(Tool("system_resources", "CPU, RAM, disk and process memory metrics.", Empty, resources, private=True))
    registry.register(Tool("http_health", "Check a public HTTP(S) endpoint; no internal addresses.", PageArgs, health, approval=True))
    registry.register(Tool("dns_check", "Resolve and validate public DNS addresses.", HostArgs, dns, approval=True))
    registry.register(Tool("tls_expiry", "Validate a public TLS endpoint and read certificate expiration.", HostArgs, certificate, approval=True))
    registry.register(Tool("github_actions", "Read recent GitHub Actions runs.", GithubArgs, github,
                           approval=True, private=bool(service.settings.github_token.get_secret_value())))
    if service.settings.log_files:
        registry.register(Tool("log_analyze", "Count error categories in an explicitly allowlisted local log.", LogArgs, logs, private=True))
    if service.settings.docker_enabled:
        registry.register(Tool("docker_status", "Read allowlisted container state via host-side Docker CLI.", ContainerArgs, docker, private=True))
        registry.register(Tool("docker_restart", "Restart one explicitly allowlisted container and verify running.", ContainerArgs,
                               restart, approval=True, mutates=True, private=True))
