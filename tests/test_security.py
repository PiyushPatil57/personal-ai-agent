import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.files import Files
from app.security.network import PublicWeb, public_addresses


def test_files_confined_and_owner_isolated(tmp_path):
    files = Files(tmp_path, 1024)
    files.write("alice", "resume.pdf", b"%PDF-test")
    assert files.read("alice", "resume.pdf") == b"%PDF-test"
    with pytest.raises(FileNotFoundError):
        files.read("bob", "resume.pdf")
    for name in ("../secrets", "C:\\Windows\\file", "..", "/etc/passwd", "a/b", "x:stream"):
        with pytest.raises(ValueError):
            files.path("alice", name)
    with pytest.raises(ValueError):
        files.write("alice", "large.txt", b"x"*1025)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "192.168.1.1", "0.0.0.0"])
async def test_private_network_rejected(ip):
    with pytest.raises(ValueError):
        await public_addresses(ip, 443)


async def test_dns_rebinding_pin_and_redirect_protection(monkeypatch):
    calls = []
    async def addresses(host, port):
        if host == "internal.test":
            raise ValueError("private")
        return ["93.184.216.34"]
    monkeypatch.setattr("app.security.network.public_addresses", addresses)

    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"location": "http://internal.test/secrets"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError):
            await PublicWeb(client).raw("https://example.test/")
    assert len(calls) == 1
    assert calls[0].url.host == "93.184.216.34"
    assert calls[0].headers["host"] == "example.test"
    assert calls[0].extensions["sni_hostname"] == "example.test"


async def test_robots_disallow_stops_page(monkeypatch):
    async def addresses(host, port):
        return ["93.184.216.34"]
    monkeypatch.setattr("app.security.network.public_addresses", addresses)
    paths = []
    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, text="User-agent: *\nDisallow: /private")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError):
            await PublicWeb(client).read("https://example.test/private")
    assert paths == ["/robots.txt"]


async def test_mixed_public_private_dns_rejected(monkeypatch):
    import asyncio
    loop = asyncio.get_running_loop()
    async def fake(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
                for ip in ["93.184.216.34", "127.0.0.1"]]
    monkeypatch.setattr(loop, "getaddrinfo", fake)
    with pytest.raises(ValueError):
        await public_addresses("mixed.test", 443)


def test_large_request_and_emergency_stop(config):
    headers = {"Authorization": "Bearer " + "x"*40}
    with TestClient(create_app(config)) as client:
        assert client.post("/tasks", content=b"x"*260000, headers=headers).status_code == 413
        assert client.post("/stop", json={"stopped": True}, headers=headers).status_code == 200
        assert client.post("/tasks", json={"instruction": "hello"}, headers=headers).status_code == 409
        assert client.get("/metrics", headers=headers).text.endswith("agent_emergency_stop 1\n")
