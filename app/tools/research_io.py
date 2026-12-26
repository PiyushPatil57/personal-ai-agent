"""Bounded research cache and durable provider pacing; no retry loops or workers."""
import asyncio
import copy
import hashlib
import json
import time
from collections import OrderedDict
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

import httpx


class ResearchUnavailable(ValueError):
    pass


class ResearchIO:
    def __init__(self, settings, web, store):
        self.settings, self.web, self.store = settings, web, store
        self.cache = OrderedDict()
        self.cache_sizes = {}
        self.next_request = {}
        self.lock = asyncio.Lock()

    def deadline(self, provider):
        key = "research_next:" + provider
        return max(self.next_request.get(key, 0), self.store.setting(key, 0) if self.store else 0)

    def defer(self, provider, seconds):
        key = "research_next:" + provider
        deadline = max(self.deadline(provider), time.time() + seconds)
        self.next_request[key] = deadline
        if self.store:
            self.store.set_setting(key, deadline)

    async def fetch(self, provider, key, loader, *, owner="", ttl=None):
        cache_key = hashlib.sha256(json.dumps([owner, provider, key], sort_keys=True).encode()).hexdigest()
        ttl = self.settings.research_cache_ttl if ttl is None else ttl
        async with self.lock:
            started = time.monotonic()
            now = time.time()
            cached = self.cache.get(cache_key)
            if cached and cached[0] > now:
                self.cache.move_to_end(cache_key)
                return copy.deepcopy(cached[1]), True, cached[2]
            self.cache.pop(cache_key, None)
            self.cache_sizes.pop(cache_key, None)
            if now < self.deadline(provider):
                delay = self.deadline(provider) - now
                if provider != "remotive" and delay <= min(self.settings.research_interval,
                                                           self.settings.research_timeout):
                    await asyncio.sleep(delay)
                else:
                    raise ResearchUnavailable("Provider cooling down")
            interval = (self.settings.remotive_interval if provider == "remotive"
                        else self.settings.research_interval)
            self.defer(provider, interval)
            try:
                remaining = self.settings.research_timeout - (time.monotonic() - started)
                async with asyncio.timeout(max(0, remaining)):
                    data = await loader()
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in {403, 429, 503}:
                    delay = self.settings.research_block_cooldown
                    retry = exc.response.headers.get("retry-after", "")
                    try:
                        delay = max(delay, float(retry))
                    except ValueError:
                        try:
                            date = parsedate_to_datetime(retry)
                            delay = max(delay, date.replace(tzinfo=date.tzinfo or timezone.utc).timestamp()-now)
                        except (ValueError, TypeError, OverflowError):
                            pass
                    self.defer(provider, delay)
                raise
            except (TimeoutError, httpx.TimeoutException, ResearchUnavailable):
                self.defer(provider, self.settings.research_block_cooldown)
                raise
            fetched = time.time()
            size = len(json.dumps(data).encode()) if ttl else 0
            if ttl and size <= self.settings.research_cache_bytes:
                self.cache[cache_key] = (fetched + ttl, copy.deepcopy(data), fetched)
                self.cache_sizes[cache_key] = size
                while (len(self.cache) > self.settings.research_cache_entries or
                       sum(self.cache_sizes.values()) > self.settings.research_cache_bytes):
                    old, _ = self.cache.popitem(last=False)
                    self.cache_sizes.pop(old, None)
            return data, False, fetched

    async def json(self, url, params=None, headers=None):
        if params:
            url += "?" + urlencode(params)
        _, status, _, body = await self.web.raw(url, max_bytes=8_000_000, redirects=0,
                                               headers=headers, timeout=self.settings.research_timeout)
        if status != 200:
            raise ResearchUnavailable("API redirect or unexpected status refused")
        return json.loads(body)


async def ddgs_search(web, query, limit, timeout):
    """Use the pinned DDGS engine with an instance-local protected transport.

    The package's impersonation/proxy transport and automatic backend selection
    are never constructed. All network I/O remains on PublicWeb's async path;
    synchronous DDGS parsing and its bridge wait run in a worker thread.
    """
    loop = asyncio.get_running_loop()
    stopped = False
    pending = None

    async def read(url):
        if stopped:
            raise ResearchUnavailable("Search cancelled")
        try:
            _, status, _, body = await web.read(url)
        except ValueError as exc:
            raise ResearchUnavailable("Public page policy refused the request") from exc
        if status != 200 or any(marker in body.lower() for marker in
                                (b"anomaly.js", b"challenge-form", b"captcha")):
            raise ResearchUnavailable("Search service restriction")
        return body.decode("utf-8", errors="replace")

    def run():
        from ddgs.engines.duckduckgo import Duckduckgo

        class ProtectedDuckduckgo(Duckduckgo):
            def __init__(self):
                # Do not initialize the library HTTP client or random user agent.
                pass

            def request(self, method, url, **kwargs):
                nonlocal pending
                if stopped or url != "https://html.duckduckgo.com/html/":
                    raise ResearchUnavailable("Unexpected DDGS destination")
                # The HTML search endpoint accepts GET form parameters too.
                target = url + "?" + urlencode(kwargs.get("data") or kwargs.get("params") or {})
                future = asyncio.run_coroutine_threadsafe(read(target), loop)
                pending = future
                # Cancellation can win the race before the worker publishes
                # its future to the event-loop coroutine's finally block.
                if stopped:
                    future.cancel()
                try:
                    return future.result(timeout=timeout)
                except BaseException:
                    future.cancel()
                    raise

        rows = ProtectedDuckduckgo().search(query, page=1) or []
        return [{"title": r.title, "url": r.href, "snippet": r.body} for r in rows[:limit]]

    try:
        return await asyncio.to_thread(run)
    finally:
        stopped = True
        if pending is not None:
            pending.cancel()
