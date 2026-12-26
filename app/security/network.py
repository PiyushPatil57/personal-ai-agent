import asyncio
import ipaddress
import socket
import time
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "PersonalAssistant/0.1 (+local personal research; respects robots.txt)"


async def public_addresses(host, port):
    if not host or host.lower() in {"localhost", "metadata.google.internal"}:
        raise ValueError("Public hostname required")
    records = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(r[4][0] for r in records))
    if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
        raise ValueError("Non-public destinations are forbidden")
    return addresses


class PublicWeb:
    """Validate every redirect and pin connections to validated DNS addresses."""
    def __init__(self, client):
        self.client = client
        self.robots = {}
        self.last = {}
        self.lock = asyncio.Lock()

    async def raw(self, url, max_bytes=1_000_000, redirects=4, *, headers=None, timeout=15):
        for _ in range(redirects + 1):
            parts = urlsplit(url)
            if parts.scheme not in {"http", "https"} or parts.username or parts.password:
                raise ValueError("Only public HTTP(S) URLs without credentials are permitted")
            port = parts.port or (443 if parts.scheme == "https" else 80)
            if port not in {80, 443}:
                raise ValueError("Only standard HTTP(S) ports allowed")
            addresses = await public_addresses(parts.hostname, port)
            ip = addresses[0]
            authority = f"[{ip}]" if ":" in ip else ip
            pinned = urlunsplit((parts.scheme, f"{authority}:{port}", parts.path or "/", parts.query, ""))
            host = parts.hostname.encode("idna").decode()
            host_header = f"[{host}]" if ":" in host else host
            async with self.client.stream("GET", pinned, headers={**(headers or {}), "Host": host_header,
                    "User-Agent": USER_AGENT}, extensions={"sni_hostname": host},
                    follow_redirects=False, timeout=timeout) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError("Redirect without destination")
                    if redirects == 0:
                        return url, response.status_code, dict(response.headers), b""
                    # Never forward integration credentials to a redirect destination.
                    headers = None
                    url = urljoin(url, location)
                    continue
                response.raise_for_status()
                chunks, size = [], 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError("Response exceeds size limit")
                    chunks.append(chunk)
                return url, response.status_code, dict(response.headers), b"".join(chunks)
        raise ValueError("Redirect limit exceeded")

    async def read(self, url):
        # Serialize web extraction to enforce crawl delays without busy CPU or many timers.
        async with self.lock:
            for _ in range(5):
                parts = urlsplit(url)
                origin = f"{parts.scheme}://{parts.netloc}"
                cached = self.robots.get(origin)
                if not cached or time.monotonic() - cached[0] > 3600:
                    parser = RobotFileParser()
                    try:
                        _, _, _, body = await self.raw(origin + "/robots.txt", 100_000)
                        parser.parse(body.decode("utf-8", errors="replace").splitlines())
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code == 404:
                            parser.parse([])
                        else:
                            # Preserve status and Retry-After for research cooldowns.
                            raise
                    self.robots[origin] = (time.monotonic(), parser)
                parser = self.robots[origin][1]
                if not parser.can_fetch(USER_AGENT, url):
                    raise ValueError("robots.txt disallows this page")
                delay = max(1, parser.crawl_delay(USER_AGENT) or parser.crawl_delay("*") or 1)
                await asyncio.sleep(max(0, delay - (time.monotonic()-self.last.get(origin, 0))))
                self.last[origin] = time.monotonic()
                # Fetch only one hop; each destination must get its own robots check.
                result = await self.raw(url, redirects=0)
                if result[1] in {301, 302, 303, 307, 308}:
                    url = urljoin(url, result[2]["location"])
                    continue
                return result
            raise ValueError("Redirect limit exceeded")
