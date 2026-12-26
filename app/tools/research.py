import hashlib
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from pydantic import Field

from app.core.models import StrictModel, ToolResult
from app.tools.registry import Tool
from app.tools.research_io import ResearchIO, ddgs_search
from app.tools.jobs import JobResearch, normalize_results, register_jobs


class SearchArgs(StrictModel):
    query: str = Field(min_length=1, max_length=300)
    limit: int = Field(default=5, ge=1, le=10)


class PageArgs(StrictModel):
    url: str = Field(max_length=2000)


class ResearchArgs(StrictModel):
    urls: list[str] = Field(min_length=1, max_length=5)
    claim_terms: list[str] = Field(default_factory=list, max_length=12)


class Research:
    def __init__(self, settings, client, web, store=None):
        self.settings, self.client, self.web, self.store = settings, client, web, store

        self.io = ResearchIO(settings, web, store)
        self.jobs = JobResearch(settings, self.io)

    async def search(self, args, owner="", providers=None):
        failures = []
        for provider in self.settings.search_provider_priority if providers is None else providers:
            if provider == "ddgs" and not self.settings.ddgs_enabled:
                failures.append({"source": provider, "error": "disabled"})
                continue
            if provider == "brave" and not self.settings.brave_key.get_secret_value():
                failures.append({"source": provider, "error": "not_configured"})
                continue
            try:
                rows, cached, fetched = await self.io.fetch(provider, args.model_dump(),
                    lambda: self._search_provider(provider, args), owner=owner)
                rows = normalize_results(rows, provider)[:args.limit]
                if rows:
                    return {"provider": provider, "results": rows, "cached": cached,
                            "fetched_at": datetime.fromtimestamp(fetched, timezone.utc).isoformat(),
                            "failures": failures, "untrusted": True,
                            "limitation": "Encyclopedia only; not vacancies" if provider == "wikipedia"
                                          else "Search leads; availability and claims are unverified"}
                failures.append({"source": provider, "error": "no_results"})
            except Exception as exc:
                failures.append({"source": provider, "error": type(exc).__name__})
        return {"provider": None, "results": [], "failures": failures, "untrusted": True,
                "limitation": "No usable results; providers may be disabled, blocked or unavailable"}

    async def _search_provider(self, provider, args):
        if provider == "ddgs":
            return await ddgs_search(self.web, args.query, args.limit, self.settings.research_timeout)
        if provider == "brave":
            if not self.settings.brave_free_tier_confirmed or self.store is None:
                raise ValueError("Confirm Brave zero-spend account limits before enabling search")
            key = "brave_requests:" + datetime.now(timezone.utc).strftime("%Y-%m")
            used = self.store.setting(key, 0)
            if used >= self.settings.brave_monthly_requests:
                raise ValueError("Monthly Brave request budget exhausted")
            self.store.set_setting(key, used + 1)
            data = await self.io.json("https://api.search.brave.com/res/v1/web/search",
                {"q": args.query, "count": args.limit},
                {"X-Subscription-Token": self.settings.brave_key.get_secret_value()})
            return [{"title": r.get("title"), "url": r.get("url"), "snippet": r.get("description", ""),
                     "publication_date": r.get("page_age")} for r in data.get("web", {}).get("results", [])]
        data = await self.io.json("https://en.wikipedia.org/w/api.php", {
            "action": "query", "list": "search", "srsearch": args.query,
            "srlimit": args.limit, "format": "json"})
        return [{"title": r["title"], "url": "https://en.wikipedia.org/wiki/" +
                 quote(r["title"].replace(" ", "_")),
                 "snippet": BeautifulSoup(r.get("snippet", ""), "html.parser").get_text(" ")}
                for r in data["query"]["search"]]

    async def page(self, url):
        final, status, headers, body = await self.web.read(url)
        mime = headers.get("content-type", "").lower()
        if not any(t in mime for t in ("text/html", "text/plain", "application/xhtml+xml")):
            raise ValueError("Only public text/HTML extraction is supported")
        soup = BeautifulSoup(body, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else final
        for element in soup(["script", "style", "nav", "footer", "noscript", "form"]):
            element.decompose()
        content = " ".join(soup.get_text(" ", strip=True).split())
        return {"url": final, "title": title, "text": content[:10000], "status": status,
                "content_hash": hashlib.sha256(content.encode()).hexdigest(), "untrusted": True}


def register_research(registry, research):
    register_jobs(registry, research.jobs)
    async def search(ctx, args):
        return ToolResult(data=await research.search(args, owner=ctx.owner))

    async def page(ctx, args):
        return ToolResult(data=await research.page(args.url))

    async def compare(ctx, args):
        sources, seen, urls, failures = [], set(), set(), []
        for url in args.urls:
            parts = urlsplit(url)
            canonical = urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, parts.query, ""))
            if canonical in urls:
                continue
            urls.add(canonical)
            try:
                result = await research.page(canonical)
                if result["content_hash"] not in seen:
                    seen.add(result["content_hash"])
                    sources.append(result)
            except Exception as exc:
                failures.append({"url": url, "error": type(exc).__name__})
        agreements = {term: [s["url"] for s in sources if term.casefold() in s["text"].casefold()]
                      for term in args.claim_terms}
        return ToolResult(data={"sources": sources, "term_occurrences": agreements, "failures": failures,
                                "caveat": "Term occurrence is evidence to review, not factual verification"})

    registry.register(Tool("web_search", "Search configured providers in priority order; fallback queries go to each enabled provider. Leads are unverified.",
                           SearchArgs, search, approval=True))
    registry.register(Tool("web_read", "Read a permitted public webpage with source URL.", PageArgs, page, approval=True))
    registry.register(Tool("research_sources", "Read up to five sources, deduplicate and compare claim terms.",
                           ResearchArgs, compare, approval=True))
