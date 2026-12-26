import httpx
import pytest

from app.core.models import TaskCreate
from app.memory.store import Store
from app.providers.manager import ProviderManager, ProvidersUnavailable


async def test_provider_fallback_and_persistent_quota(config):
    config.free_tier_confirmed = True
    config.groq_key = config.api_token
    config.gemini_key = config.api_token
    config.daily_requests = 1
    requests = []
    def handler(request):
        requests.append(request.url.host)
        if request.url.host == "api.groq.com":
            return httpx.Response(401)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"action":"finish","answer":"ok"}'}}],
                                         "usage": {"total_tokens": 30}})
    store = Store(config.data_dir / "test.db")
    task = store.create_task("alice", TaskCreate(instruction="hello", allow_ai=True))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = ProviderManager(config, store, client)
        assert (await provider.decide([{"role": "user", "content": "hello"}], task)).answer == "ok"
        with pytest.raises(ProvidersUnavailable):
            await provider.decide([{"role": "user", "content": "hello"}], task)
    assert requests == ["api.groq.com", "generativelanguage.googleapis.com"]
    rows = store.query("SELECT * FROM usage")
    assert sum(r["requests"] for r in rows) == 2
    assert sum(r["actual"] for r in rows) == 30
    store.close()


async def test_free_tier_confirmation_required(config):
    store = Store(config.data_dir / "test.db")
    task = store.create_task("a", TaskCreate(instruction="hello"))
    provider = ProviderManager(config, store, None)
    with pytest.raises(ProvidersUnavailable):
        await provider.decide([], task)
    assert store.query("SELECT * FROM usage") == []
    store.close()


async def test_429_backoff_then_fallback(config, monkeypatch):
    config.free_tier_confirmed = True
    config.groq_key = config.api_token
    config.gemini_key = config.api_token
    sleeps, calls = [], []
    async def sleep(seconds):
        sleeps.append(seconds)
    monkeypatch.setattr("app.providers.manager.asyncio.sleep", sleep)
    def handler(request):
        calls.append(request.url.host)
        if request.url.host == "api.groq.com":
            return httpx.Response(429)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"action":"finish"}'}}]})
    store = Store(config.data_dir / "test.db")
    task = store.create_task("a", TaskCreate(instruction="hi"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await ProviderManager(config, store, client).decide([], task)
    assert calls.count("api.groq.com") == 2
    assert 2 in sleeps
    store.close()
