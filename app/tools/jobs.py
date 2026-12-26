"""Read-only public job feeds. A published posting is evidence, not a hiring guarantee."""
import asyncio
import ipaddress
import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from pydantic import Field

from app.core.models import StrictModel, ToolResult
from app.tools.registry import Tool


class JobQuery(StrictModel):
    query: str = Field(default="", max_length=300)
    location: str = Field(default="", max_length=200)
    limit: int = Field(default=5, ge=1, le=10)


class BoardQuery(JobQuery):
    board: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")


def public_url(value):
    """Validate result links without fetching them; PublicWeb revalidates DNS on reads."""
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        p = urlsplit(value)
        if (p.scheme not in {"http", "https"} or not p.hostname or p.username or p.password
                or p.port not in {None, 80, 443} or p.hostname.lower() == "localhost"
                or "." not in p.hostname):
            return None
        try:
            if not ipaddress.ip_address(p.hostname).is_global:
                return None
        except ValueError:
            pass
        return urlunsplit((p.scheme, p.netloc.lower(), p.path or "/", p.query, ""))
    except ValueError:
        return None


def canonical(url):
    p = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}]
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(sorted(query)), ""))


def normalize_results(rows, source):
    result, seen = [], set()
    for row in rows:
        url = public_url(row.get("url"))
        if not url or canonical(url) in seen:
            continue
        seen.add(canonical(url))
        result.append({**row, "title": row.get("title") or None, "url": url, "source": source,
                       "snippet": str(row.get("snippet") or "")[:1200],
                       "publication_date": row.get("publication_date") or None})
    return result


def plain(value):
    return BeautifulSoup(unescape(str(value or "")), "html.parser").get_text(" ", strip=True)


def normalize_jobs(provider, payload, board, company):
    rows = payload if provider == "lever" else payload["jobs"]
    if not isinstance(rows, list):
        raise ValueError("Invalid job feed")
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if provider == "greenhouse":
            title, url = row.get("title"), row.get("absolute_url")
            location = (row.get("location") or {}).get("name")
            description = plain(row.get("content"))
            active = bool(row.get("id") and row.get("internal_job_id"))
            salary = row.get("pay_input_ranges") or None
            published = row.get("first_published")
        elif provider == "lever":
            title, url = row.get("text"), row.get("hostedUrl")
            location = (row.get("categories") or {}).get("location")
            description = plain(row.get("descriptionPlain") or row.get("description"))
            description += " " + " ".join(plain(x.get("content")) for x in row.get("lists", []))
            active = bool(row.get("id"))
            salary = row.get("salaryRange") or row.get("salaryDescriptionPlain") or None
            published = None
            if isinstance(row.get("createdAt"), (int, float)):
                try:
                    published = datetime.fromtimestamp(row["createdAt"]/1000, timezone.utc).isoformat()
                except (ValueError, OverflowError, OSError):
                    pass
        else:
            title, url = row.get("title"), row.get("url")
            location = row.get("candidate_required_location")
            description = plain(row.get("description"))
            active = False  # Remotive is delayed; employer availability is not independently checked.
            salary, published = row.get("salary") or None, row.get("publication_date")
        experience = re.search(r"\b\d+(?:\s*[-–]\s*\d+)?\+?\s+years?(?:\s+of)?\s+experience\b",
                               description, re.I)
        if not salary:
            # Quote only an explicitly labelled compensation statement, never
            # turn an arbitrary monetary amount (e.g. a training budget) into pay.
            disclosed = re.search(r"\b(?:salary|base pay|compensation)\s*[:–-]\s*"
                                  r"[^.;\n]{0,100}(?:[$€£₹]|USD|INR|EUR|GBP)\s*\d[^;\n]{0,100}",
                                  description, re.I)
            salary = disclosed.group(0) if disclosed else None
        application = public_url(row.get("applyUrl") if provider == "lever" else url)
        result.append({"title": title, "role": title, "url": url,
                       "company": row.get("company_name") or company or None,
                       "company_source": "feed" if row.get("company_name") else "configuration" if company else None,
                       "board": board, "location": location or None,
                       "experience": experience.group(0) if experience else None,
                       "salary": salary, "application_url": application,
                       "snippet": description[:1200], "publication_date": published,
                       "updated_at": row.get("updated_at"),
                       "status": "verified_active" if active and application else "unverified",
                       "verification": "Published on employer API at checked_at" if active and application
                                       else "Listing only; employer vacancy not verified",
                       "source_id": str(row["id"]) if row.get("id") else None})
    return normalize_results(result, provider)


class JobResearch:
    def __init__(self, settings, io):
        self.settings, self.io = settings, io

    async def search(self, provider, args, board=None, *, roles=None, locations=None):
        if provider == "greenhouse":
            url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
            params, company = {"content": "true"}, self.settings.greenhouse_boards.get(board)
        elif provider == "lever":
            host = "api.eu.lever.co" if self.settings.lever_region == "eu" else "api.lever.co"
            url = f"https://{host}/v0/postings/{board}"
            params, company = {"mode": "json", "limit": 100}, self.settings.lever_boards.get(board)
        else:
            url, params, company = "https://remotive.com/api/remote-jobs", None, None

        async def load():
            payload = await self.io.json(url, params)
            return await asyncio.to_thread(normalize_jobs, provider, payload, board, company)

        try:
            rows, cached, fetched = await self.io.fetch(provider, [url, params], load,
                ttl=max(self.settings.research_cache_ttl, self.settings.remotive_interval)
                    if provider == "remotive" else None)
            checked = datetime.fromtimestamp(fetched, timezone.utc).isoformat()
            terms = args.query.casefold().split()
            matches = [dict(r, checked_at=checked, cached=cached) for r in rows
                       if all(t in (str(r["role"] or "") + " " + r["snippet"]).casefold() for t in terms)
                       and args.location.casefold() in (r["location"] or "").casefold()
                       and (not roles or any(role.casefold() in (r["role"] or "").casefold() for role in roles))
                       and (not locations or any(loc.casefold() in (r["location"] or "").casefold()
                                                 for loc in locations))]
            return {"results": matches[:args.limit], "source": provider, "cached": cached,
                    "checked_at": checked, "failures": [], "untrusted": True,
                    "limitation": "Published at check time; may close later. Filters use literal words. " +
                    ("Remotive feed is delayed 24 hours; retain Remotive attribution and links."
                     if provider == "remotive" else "Lever reads at most 100 postings per board."
                     if provider == "lever" else "Prospect posts are unverified; salary may be absent.")}
        except Exception as exc:
            return {"results": [], "source": provider, "failures": [{"source": provider,
                    "board": board, "error": type(exc).__name__}], "untrusted": True}

    async def aggregate(self, args, *, roles=None, locations=None):
        results, failures, seen = [], [], set()
        for provider in self.settings.job_provider_priority:
            boards = (self.settings.greenhouse_boards if provider == "greenhouse"
                      else self.settings.lever_boards if provider == "lever" else {None: None})
            if not boards:
                failures.append({"source": provider, "error": "no_boards_configured"})
            for board in boards:
                response = await self.search(provider, args, board, roles=roles, locations=locations)
                failures.extend(response["failures"])
                for row in response["results"]:
                    key = canonical(row.get("application_url") or row["url"])
                    if key not in seen:
                        seen.add(key)
                        results.append(row)
                if len(results) >= args.limit:
                    return {"results": results[:args.limit], "failures": failures, "untrusted": True}
        return {"results": results[:args.limit], "failures": failures, "untrusted": True}


def register_jobs(registry, jobs):
    for provider in ("greenhouse", "lever", "remotive"):
        async def run(ctx, args, provider=provider):
            return ToolResult(data=await jobs.search(provider, args, getattr(args, "board", None)))
        registry.register(Tool(provider + "_jobs", "Read public " + provider +
                               " job postings; missing details are unknown. No applications submitted.",
                               JobQuery if provider == "remotive" else BoardQuery, run, approval=True))
