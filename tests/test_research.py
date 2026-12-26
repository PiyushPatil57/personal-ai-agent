import asyncio
import json
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.agents.career import register_career
from app.config import Settings
from app.core.controller import Controller
from app.core.models import Call, TaskCreate
from app.memory.store import Store
from app.security.network import PublicWeb
from app.tools.jobs import BoardQuery, JobQuery, normalize_jobs, normalize_results
from app.tools.registry import Registry
from app.tools.research import Research, SearchArgs, register_research
from app.tools.research_io import ResearchIO, ResearchUnavailable, ddgs_search


@pytest.fixture
def network(monkeypatch):
    async def addresses(host, port):
        if host == "internal.test":
            raise ValueError("Non-public destination")
        return ["93.184.216.34"]
    monkeypatch.setattr("app.security.network.public_addresses", addresses)


def wiki():
    return {"query": {"search": [{"title": "Python", "snippet": "<b>Language</b>",
                                    "timestamp": "2026-01-01"}]}}


def greenhouse():
    return {"jobs": [{"id": 1, "internal_job_id": 22, "title": "Platform Engineer",
                      "absolute_url": "https://jobs.example.org/1", "location": {"name": "Pune"},
                      "content": "AWS. 3+ years of experience. Training budget $1000.",
                      "updated_at": "2026-01-01"}]}


async def test_search_priority_fallback_cache_normalization(config, network):
    config.brave_key = SecretStr("do-not-log-this")
    config.brave_free_tier_confirmed = True
    config.search_provider_priority = ["brave", "wikipedia"]
    calls = []
    def handler(request):
        calls.append(request)
        if request.headers["host"] == "api.search.brave.com":
            return httpx.Response(429, headers={"Retry-After": "7200"})
        return httpx.Response(200, json=wiki())
    store = Store(config.data_dir / "test.db")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        research = Research(config, client, PublicWeb(client), store)
        first = await research.search(SearchArgs(query="python"), owner="alice")
        second = await research.search(SearchArgs(query="python"), owner="alice")
        assert first["provider"] == "wikipedia" and second["cached"]
        assert len(calls) == 2
        assert first["results"][0]["publication_date"] is None  # edit date is not publication
        assert first["results"][0]["snippet"] == "Language"
        assert first["results"][0]["source"] == "wikipedia"
        assert store.setting("brave_requests:" + time.strftime("%Y-%m", time.gmtime())) == 1
        assert research.io.deadline("brave") > time.time() + 7100
        assert "do-not-log-this" not in json.dumps(first)
        assert calls[0].url.host == "93.184.216.34"
        assert "X-Subscription-Token" not in calls[1].headers
    store.close()


async def test_cache_is_owner_scoped_expires_and_is_bounded(config):
    config.research_interval = 0
    config.research_cache_entries = 1
    io = ResearchIO(config, None, None)
    calls = []
    async def load():
        calls.append(1)
        return ["result"]
    a = await io.fetch("wikipedia", "query", load, owner="alice")
    a[0].append("mutation")
    assert (await io.fetch("wikipedia", "query", load, owner="alice"))[0] == ["result"]
    await io.fetch("wikipedia", "query", load, owner="bob")
    assert len(calls) == 2 and len(io.cache) == 1
    key = next(iter(io.cache))
    io.cache[key] = (0, [], 0)
    await io.fetch("wikipedia", "query", load, owner="bob")
    assert len(calls) == 3


@pytest.mark.parametrize("bad", ["../private", "https://internal.test", "foo?bar=1", "a/b", "a%2fb"])
def test_board_identifiers_cannot_change_destination(bad):
    with pytest.raises(ValidationError):
        BoardQuery(board=bad)


@pytest.mark.parametrize("field,value", [("search_provider_priority", ["unknown"]),
                                        ("job_provider_priority", ["lever", "lever"]),
                                        ("remotive_interval", 1), ("lever_region", "elsewhere"),
                                        ("greenhouse_boards", {"../x": "X"})])
def test_research_settings_validation(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, api_token="x"*40, **{field: value})


def test_jobs_preserve_unknowns_and_prospect_status():
    payload = greenhouse()
    payload["jobs"].append({**payload["jobs"][0], "id": 2, "internal_job_id": None,
                            "absolute_url": "https://jobs.example.org/prospects"})
    rows = normalize_jobs("greenhouse", payload, "example", None)
    assert rows[0]["company"] is None and rows[0]["salary"] is None
    assert rows[0]["publication_date"] is None
    assert rows[0]["experience"] == "3+ years of experience"
    assert rows[0]["status"] == "verified_active" and rows[1]["status"] == "unverified"
    assert rows[0]["application_url"] == rows[0]["url"]


def test_lever_disclosed_salary_and_remotive_unverified():
    rows = normalize_jobs("lever", [{"id": "x", "text": "SRE", "hostedUrl": "https://jobs.lever.co/a/x",
        "applyUrl": "https://jobs.lever.co/a/x/apply", "categories": {"location": "Remote India"},
        "salaryRange": {"min": 100, "max": 200, "currency": "USD", "interval": "year"},
        "createdAt": 1700000000000}], "a", "Acme")
    assert rows[0]["salary"]["currency"] == "USD"
    assert rows[0]["company_source"] == "configuration" and rows[0]["publication_date"]
    assert rows[0]["experience"] is None and rows[0]["status"] == "verified_active"
    rows = normalize_jobs("remotive", {"jobs": [{"id": 1, "title": "SRE", "company_name": "Acme",
        "url": "https://remotive.com/remote-jobs/1", "salary": "", "publication_date": "2026-01-01"}]}, None, None)
    assert rows[0]["status"] == "unverified" and rows[0]["salary"] is None
    assert rows[0]["source"] == "remotive" and rows[0]["company"] == "Acme"


def test_dedup_preserves_identity_parameters_and_rejects_unsafe_links():
    rows = normalize_results([{"url": u} for u in ["https://example.org/job?id=1&utm_source=a",
        "https://EXAMPLE.org/job?id=1#top", "https://example.org/job?id=2", "file:///secret",
        "http://127.0.0.1/private", "https://user:password@example.org", "javascript:alert(1)"]], "ddgs")
    assert len(rows) == 2


async def test_job_feeds_mocked_and_remotive_shared_cache(config, network):
    config.greenhouse_boards = {"acme": "Acme"}
    calls = []
    def handler(request):
        calls.append(request)
        if request.headers["host"] == "boards-api.greenhouse.io":
            assert request.url.params["content"] == "true"
            return httpx.Response(200, json=greenhouse())
        return httpx.Response(200, json={"jobs": [{"id": 1, "title": "SRE",
            "url": "https://remotive.com/remote-jobs/1", "company_name": "Acme"}]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        research = Research(config, client, PublicWeb(client))
        jobs = research.jobs
        first = await jobs.search("greenhouse", BoardQuery(board="acme", query="platform", location="pune"), "acme")
        assert first["results"][0]["company"] == "Acme" and first["checked_at"]
        await jobs.search("remotive", JobQuery(query="SRE"))
        other = await jobs.search("remotive", JobQuery(query="unrelated"))
        assert other["cached"] and not other["results"]
        assert len(calls) == 2


async def test_remotive_pacing_survives_restart(config, network):
    store = Store(config.data_dir / "test.db")
    io = ResearchIO(config, None, store)
    io.defer("remotive", config.remotive_interval)
    store.close()
    store = Store(config.data_dir / "test.db")
    async def forbidden():
        pytest.fail("Must not fetch during persisted cooldown")
    with pytest.raises(ResearchUnavailable):
        await ResearchIO(config, None, store).fetch("remotive", "different-query", forbidden)
    store.close()


async def test_ddgs_uses_worker_and_protected_transport(monkeypatch):
    pytest.importorskip("ddgs")
    from ddgs.engines.duckduckgo import Duckduckgo
    main_thread = threading.get_ident()
    original = Duckduckgo.extract_results
    def extract(self, html):
        assert threading.get_ident() != main_thread
        return original(self, html)
    monkeypatch.setattr(Duckduckgo, "extract_results", extract)
    def forbidden(*args, **kwargs):
        pytest.fail("Default DDGS transport must not be constructed")
    monkeypatch.setattr(Duckduckgo, "__init__", forbidden)
    async def read(url):
        assert threading.get_ident() == main_thread
        assert url.startswith("https://html.duckduckgo.com/html/?q=python")
        return url, 200, {}, b'<div class="body"><h2>Python</h2><a href="https://python.org/">Language</a></div>'
    rows = await ddgs_search(SimpleNamespace(read=read), "python", 5, 3)
    assert rows[0]["url"] == "https://python.org/"


async def test_ddgs_challenge_falls_back_without_retry(config, monkeypatch, network):
    pytest.importorskip("ddgs")
    config.ddgs_enabled = True
    config.search_provider_priority = ["ddgs", "wikipedia"]
    calls = []
    async def read(url):
        calls.append(url)
        return url, 202, {}, b"challenge-form captcha"
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=wiki()))) as client:
        web = PublicWeb(client)
        monkeypatch.setattr(web, "read", read)
        research = Research(config, client, web)
        result = await research.search(SearchArgs(query="python"))
        assert result["provider"] == "wikipedia" and len(calls) == 1
        assert research.io.deadline("ddgs") > time.time() + 3500


async def test_timeout_fallback_and_cancellation(config, monkeypatch, network):
    config.research_timeout = .02
    config.ddgs_enabled = True
    config.search_provider_priority = ["ddgs", "wikipedia"]
    async def slow(*args):
        await asyncio.sleep(60)
    monkeypatch.setattr("app.tools.research.ddgs_search", slow)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=wiki()))) as client:
        research = Research(config, client, PublicWeb(client))
        result = await research.search(SearchArgs(query="python"))
        assert result["provider"] == "wikipedia"
        assert result["failures"][0]["error"] == "TimeoutError"
        task = asyncio.create_task(research.io.fetch("other", "x", slow))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def test_api_redirect_and_private_destination_refused(config, network):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"location": "http://internal.test/private"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        io = ResearchIO(config, PublicWeb(client), None)
        with pytest.raises(ResearchUnavailable):
            await io.json("https://api.lever.co/v0/postings/acme")
        with pytest.raises(ValueError):
            await io.json("https://internal.test/private")
    assert len(calls) == 1


@pytest.mark.parametrize("tool,args", [("web_search", {"query": "python"}),
    ("greenhouse_jobs", {"board": "acme"}), ("lever_jobs", {"board": "acme"}),
    ("remotive_jobs", {}), ("job_search", {"query": "SRE"})])
async def test_all_research_tools_wait_for_external_approval(config, tool, args):
    store, registry = Store(config.data_dir / "test.db"), Registry()
    research = Research(config, None, None, store)
    register_research(registry, research)
    register_career(registry, SimpleNamespace(settings=config, research=research, store=store))
    controller = Controller(config, store, None, registry)
    task = controller.submit("alice", TaskCreate(instruction="research", direct=Call(tool=tool, arguments=args)))
    await controller.run(task)
    assert store.task(task)["state"] == "waiting"
    assert store.one("SELECT kind FROM approvals")["kind"] == "tool"
    assert not research.io.next_request
    controller.resolve(task, False, "alice")
    assert store.task(task)["state"] == "rejected"
    store.close()


async def test_job_search_never_uses_wikipedia_as_vacancies(config, network):
    config.job_provider_priority = ["greenhouse"]
    config.search_provider_priority = ["wikipedia"]
    registry = Registry()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: pytest.fail("No provider enabled"))) as client:
        research = Research(config, client, PublicWeb(client))
        register_career(registry, SimpleNamespace(settings=config, research=research))
        tool = registry.get("job_search")
        result = await tool.run(SimpleNamespace(owner="alice"), tool.schema(query="SRE"))
        assert result.data["results"] == []


async def test_approved_job_task_completes_without_changing_existing_memory(config, network):
    store, registry = Store(config.data_dir / "test.db"), Registry()
    store.set_setting("existing_preference", "preserved")
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=greenhouse())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        research = Research(config, client, PublicWeb(client), store)
        register_research(registry, research)
        controller = Controller(config, store, None, registry)
        task = controller.submit("alice", TaskCreate(instruction="jobs", direct=Call(
            tool="greenhouse_jobs", arguments={"board": "acme"})))
        await controller.run(task)
        assert not calls
        with pytest.raises(KeyError):
            controller.resolve(task, True, "bob")
        controller.resolve(task, True, "alice")
        await controller.run(task)
        assert store.task(task)["state"] == "completed" and len(calls) == 1
        result = json.loads(store.one("SELECT result FROM steps")["result"])
        assert result["results"][0]["status"] == "verified_active"
        assert store.setting("existing_preference") == "preserved"
        assert store.one("PRAGMA user_version")["user_version"] == 1
    store.close()


@pytest.mark.parametrize("confirmed,budget", [(False, 0), (True, 100)])
async def test_brave_zero_spend_guard_and_budget(config, network, confirmed, budget):
    config.brave_key = SecretStr("secret")
    config.brave_free_tier_confirmed = confirmed
    config.search_provider_priority = ["brave", "wikipedia"]
    store = Store(config.data_dir / "test.db")
    store.set_setting("brave_requests:" + time.strftime("%Y-%m", time.gmtime()), budget)
    calls = []
    def handler(request):
        calls.append(request)
        assert request.headers["host"] == "en.wikipedia.org"
        return httpx.Response(200, json=wiki())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await Research(config, client, PublicWeb(client), store).search(SearchArgs(query="python"))
        assert result["provider"] == "wikipedia" and len(calls) == 1
    store.close()


async def test_job_provider_failure_falls_back_to_eu_lever(config, network):
    config.greenhouse_boards = {"acme": "Acme"}
    config.lever_boards = {"acme": "Acme"}
    config.lever_region = "eu"
    calls = []
    def handler(request):
        calls.append(request)
        if request.headers["host"] == "boards-api.greenhouse.io":
            return httpx.Response(200, text="not JSON")
        assert request.headers["host"] == "api.eu.lever.co"
        assert request.url.params["mode"] == "json"
        return httpx.Response(200, json=[{"id": "x", "text": "SRE", "hostedUrl": "https://jobs.lever.co/acme/x",
                                        "applyUrl": "https://jobs.lever.co/acme/x/apply"}])
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        research = Research(config, client, PublicWeb(client))
        result = await research.jobs.aggregate(JobQuery(limit=1))
        assert result["results"][0]["source"] == "lever"
        assert result["failures"][0]["error"] == "JSONDecodeError"
        assert len(calls) == 2


async def test_missing_ddgs_dependency_falls_back(config, network, monkeypatch):
    config.ddgs_enabled = True
    config.search_provider_priority = ["ddgs", "wikipedia"]
    async def missing(*args):
        raise ImportError("optional package not installed")
    monkeypatch.setattr("app.tools.research.ddgs_search", missing)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=wiki()))) as client:
        result = await Research(config, client, PublicWeb(client)).search(SearchArgs(query="python"))
        assert result["provider"] == "wikipedia" and result["failures"][0]["error"] == "ImportError"


async def test_robots_rate_limit_preserves_retry_after(config, network):
    from email.utils import formatdate
    config.ddgs_enabled = True
    config.search_provider_priority = ["ddgs"]
    def handler(request):
        assert request.url.path == "/robots.txt"
        return httpx.Response(429, headers={"Retry-After": formatdate(time.time() + 8000, usegmt=True)})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        research = Research(config, client, PublicWeb(client))
        result = await research.search(SearchArgs(query="python"))
        assert not result["results"]
        assert research.io.deadline("ddgs") > time.time() + 7900


async def test_cache_payload_byte_budget(config):
    config.research_cache_bytes = 20
    config.research_interval = 0
    io = ResearchIO(config, None, None)
    async def load():
        return "x" * 12
    await io.fetch("a", "one", load)
    await io.fetch("b", "two", load)
    assert len(io.cache) == 1 and sum(io.cache_sizes.values()) <= 20


async def test_ddgs_private_redirect_never_fetches_private_host(config, network):
    config.ddgs_enabled = True
    config.search_provider_priority = ["ddgs"]
    requests = []
    def handler(request):
        requests.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "http://internal.test/private"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await Research(config, client, PublicWeb(client)).search(SearchArgs(query="python"))
        assert not result["results"]
        assert len(requests) == 2
        assert all(r.headers["host"] == "html.duckduckgo.com" for r in requests)


async def test_cancel_ddgs_cancels_bridged_network_operation():
    entered, cancelled = asyncio.Event(), asyncio.Event()
    async def read(url):
        entered.set()
        try:
            await asyncio.sleep(60)
        finally:
            cancelled.set()
    task = asyncio.create_task(ddgs_search(SimpleNamespace(read=read), "python", 5, 2))
    await asyncio.wait_for(entered.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(cancelled.wait(), 1)


async def test_http_client_timeout_sets_cooldown(config, network):
    def handler(request):
        raise httpx.ReadTimeout("test", request=request)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        io = ResearchIO(config, PublicWeb(client), None)
        with pytest.raises(httpx.ReadTimeout):
            await io.fetch("lever", "board", lambda: io.json("https://api.lever.co/v0/postings/acme"))
        assert io.deadline("lever") > time.time() + 3500


async def test_default_job_preferences_filter_all_rows_before_limit(config, network):
    config.job_provider_priority = ["greenhouse"]
    config.greenhouse_boards = {"acme": "Acme"}
    payload = greenhouse()
    payload["jobs"].insert(0, {**payload["jobs"][0], "id": 2, "title": "Sales manager",
                             "absolute_url": "https://jobs.example.org/2"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload))) as client:
        jobs = Research(config, client, PublicWeb(client)).jobs
        result = await jobs.aggregate(JobQuery(limit=1), roles=config.job_roles, locations=config.job_locations)
        assert result["results"][0]["role"] == "Platform Engineer"
