# Research engine

The engine is on demand and requires no AI key. Existing SQLite data, approvals,
Telegram, private-result disclosure, scheduling and application tracking are
unchanged. No new process, browser automation or local model is required.

## Configuration

All settings are optional additions to the existing configuration. `.env.example`
documents them; do not copy it over an existing `.env`. Process environment
variables override `.env`. Lists/maps use JSON syntax.

| Setting | Default | Meaning |
| --- | --- | --- |
| `DDGS_ENABLED` | `false` | Opt in after installing the optional dependency lock |
| `SEARCH_PROVIDER_PRIORITY` | `["brave","ddgs","wikipedia"]` | Ordered general-search fallback; unknown/duplicate names rejected |
| `RESEARCH_TIMEOUT` | `8` | Seconds per provider fetch, including parsing/robots checks |
| `RESEARCH_INTERVAL` | `2` | Minimum seconds between requests per provider; minimum 1 |
| `RESEARCH_CACHE_TTL` | `900` | Snapshot lifetime in seconds; 0 disables normal caching |
| `RESEARCH_CACHE_ENTRIES` | `64` | Maximum cached snapshots |
| `RESEARCH_CACHE_BYTES` | `8000000` | Maximum serialized cache payload bytes; Python object overhead is additional |
| `RESEARCH_BLOCK_COOLDOWN` | `3600` | Minimum cooldown for challenges, timeouts and HTTP 403/429/503 |
| `JOB_PROVIDER_PRIORITY` | `["greenhouse","lever","remotive"]` | Ordered job sources |
| `GREENHOUSE_BOARDS` | `{}` | Known public board IDs mapped to employer names; at most 5 |
| `LEVER_BOARDS` | `{}` | Known public site IDs mapped to employer names; at most 5 |
| `LEVER_REGION` | `global` | `global` or `eu`, for both dedicated and aggregate Lever tools |
| `REMOTIVE_INTERVAL` | `21600` | Minimum seconds across all Remotive requests; cannot be lowered below six hours |

Brave retains `BRAVE_KEY`, `BRAVE_FREE_TIER_CONFIRMED`, and
`BRAVE_MONTHLY_REQUESTS`. No key, paid plan or Brave account is necessary for the
new sources. Its local monthly budget is reserved before sending, including failed
requests. Cache hits do not consume it. Account billing controls remain your responsibility.

Use a board identifier from the employer's public careers URL, not a full URL.
For example, the final site segment in `jobs.lever.co/<site>` is the Lever ID.
Configured employer names are explicitly labelled as configuration provenance.
Dedicated board calls work without a configured map; the company stays null if
the feed does not supply it. Board IDs accept only letters, digits, `_` and `-`.

## Behavior and limits

`web_search` returns the first nonempty usable provider result. Disabled providers,
missing dependencies/keys, malformed responses, failures, empty results and
cooldowns produce safe diagnostics and fall through. No same-provider retry loop
is used. Wikipedia results are explicitly encyclopedia-only.

`job_search` reads configured employer boards in priority order, then Remotive
until enough results are collected. If none match, it tries configured general web
providers excluding Wikipedia. Dedicated tools are `greenhouse_jobs`, `lever_jobs`
and `remotive_jobs`. They return up to ten records, accept optional literal query
and location filters, and never submit applications. Query words are AND-matched
against role and the first 1,200 description characters; location is a literal
substring. An empty dedicated-tool query accepts any role. An empty `job_search`
query preserves preference-based research: configured roles and locations are
matched as literal alternatives on feeds, and used to construct the web fallback
query. Preferences are returned as context; salary, experience and notice-period
compatibility are never assumed. Explicit queries override the default filters.

Search results contain `title`, `url`, `source`, `snippet`, `publication_date`.
Unavailable dates are null; an update timestamp is not substituted for publication.
Job results additionally contain `company`, `company_source`, `role`, `location`,
`experience`, `salary`, `application_url`, `source_id`, `board`, `status`, and
`verification`. Employer/feed observations include `checked_at` and `cached`.
General search job leads have unknown job fields and no invented application URL.

- `verified_active`: a non-prospect Greenhouse job or published Lever posting was
  observed on the employer API at `checked_at`, with an application URL. This
  does not prove the employer is still accepting applicants later or that a role
  is suitable. A cached record retains the original check timestamp.
- `unverified`: general search lead, Greenhouse prospect post, incomplete posting,
  or Remotive listing whose employer availability was not independently checked.
- Null means unknown. Experience is an exact quoted numeric-years phrase when
  recognized. Salary is a provided structured field or an explicitly labelled
  compensation excerpt; currencies/periods are never inferred. Wording that the
  conservative extractor does not recognize remains null; read the source.

Deduplication removes fragments and common tracking parameters while retaining
job identity parameters. Aggregate jobs also deduplicate application URLs.
Different URLs with the same job title are not merged speculatively.

Only public endpoints are used:

- [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html):
  `https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true`.
  Published jobs require no credentials; prospect posts are distinguished.
- [Lever Postings API](https://github.com/lever/postings-api):
  `https://api.lever.co/v0/postings/{board}?mode=json&limit=100`, or the EU host.
  Coverage is limited to the first 100 posts per board; no claim of exhaustive
  search or absence of vacancies is made.
- [Remotive public API](https://github.com/remotive-com/remote-jobs-api):
  `https://remotive.com/api/remote-jobs`. Its feed is delayed by 24 hours and the
  documentation recommends no more than four fetches daily. A full bounded feed
  is cached for at least six hours and queries are filtered locally. Keep the
  Remotive source name and returned link; do not syndicate into third-party job
  sites or gate its listings behind email collection.

The [DDGS package](https://github.com/deedy5/ddgs) is pinned to 9.10.0 in the
optional dependency files. Its DuckDuckGo engine runs through an instance-local
transport override: one GET to the HTML endpoint with form parameters, protected
by `PublicWeb` and robots checks. The package's normal client, randomized browser
identity, proxy environment settings and automatic backend selection are unused.
No CAPTCHA solving or anti-bot workaround is attempted. A blocked service simply
becomes unavailable. The package has lightweight parser/HTTP dependencies,
including unused transport dependencies; it does not install a browser or model.
Review and test this adapter before changing the pin because it uses engine APIs.

All external entry points keep exact-argument approval, even for cache hits.
Approval includes configured fallback providers. Private results still need their
existing separate AI-disclosure approval. Search queries should be reviewed for
private information. HTTP requests use public DNS validation, pinned IPs and TLS
hostname verification. API redirects are refused; HTML redirects keep per-hop
robots/network checks. API bodies are capped at 8 MB, HTML at 1 MB. HTTP Retry-After
seconds or dates extend the persisted cooldown. No retries evade restrictions.

The cache is in memory, with search entries scoped to the controller owner and
public job feeds shared. Cooldowns and Brave usage use the existing SQLite
settings table. Restarting loses cached snapshots but preserves cooldowns; a
Remotive request may therefore return unavailable until the next window. Do not
delete cooldown records or restart with a new database to evade provider limits.
No stale-on-error snapshot is silently substituted. Many boards or slow providers
may exhaust the existing `TOOL_TIMEOUT`; reduce the board list or adjust that
bounded setting (maximum 120 seconds). Search failures return empty results plus
diagnostics, not an assertion that no jobs exist.

## PowerShell live testing

Automated tests use mocked external APIs. The following commands perform real
read-only requests only after you approve each task. They do not edit `.env`.
Stop any previously launched instance before starting one against the same SQLite
directory, or use that instance's API instead. Do not run two Telegram pollers.

In the server terminal:

```powershell
Set-Location 'C:\Users\PIYUSH\OneDrive\Desktop\Personal Autonomous AI Agent\personal-ai-agent'
.\.venv\Scripts\python.exe -m pip install -r requirements-research.lock.txt
$env:DDGS_ENABLED = 'true'
$env:SEARCH_PROVIDER_PRIORITY = '["ddgs","wikipedia"]'
# Existing API_TOKEN, data directory and Telegram settings are read normally.
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

In a second PowerShell terminal, enter the existing API token securely (it is not
printed or placed in command history):

```powershell
$researchToken = Read-Host 'Existing API_TOKEN' -AsSecureString
$researchHeaders = @{ Authorization = 'Bearer ' + [System.Net.NetworkCredential]::new('', $researchToken).Password }
$researchBase = 'http://127.0.0.1:8000'
Invoke-RestMethod "$researchBase/health" -Headers $researchHeaders

function Submit-ResearchTask([string]$Tool, [hashtable]$Arguments) {
    $body = @{ instruction = 'Read-only research smoke test'; direct = @{ tool = $Tool; arguments = $Arguments } } | ConvertTo-Json -Depth 8
    (Invoke-RestMethod "$researchBase/tasks" -Method Post -Headers $researchHeaders -ContentType 'application/json' -Body $body).id
}

$researchTaskId = Submit-ResearchTask 'web_search' @{ query = 'Python asyncio documentation'; limit = 3 }
```

Inspect the pending exact arguments before approval. Run this block for each
submitted task; it stops if the task does not reach approval within 20 seconds:

```powershell
$researchDeadline = (Get-Date).AddSeconds(20)
do {
    $researchDetail = Invoke-RestMethod "$researchBase/tasks/$researchTaskId" -Headers $researchHeaders
    if ($researchDetail.task.state -in @('waiting','completed','failed','rejected','cancelled','uncertain')) { break }
    Start-Sleep -Milliseconds 250
} while ((Get-Date) -lt $researchDeadline)
if ($researchDetail.task.state -ne 'waiting') { throw "Expected approval; state: $($researchDetail.task.state)" }
$researchDetail.approvals | Select-Object kind, state, payload | Format-List
if ((Read-Host 'Type APPROVE to send these exact research arguments') -eq 'APPROVE') {
    Invoke-RestMethod "$researchBase/tasks/$researchTaskId/approve" -Method Post -Headers $researchHeaders
} else {
    Invoke-RestMethod "$researchBase/tasks/$researchTaskId/reject" -Method Post -Headers $researchHeaders
}

$researchDeadline = (Get-Date).AddSeconds(125)
do {
    $researchDetail = Invoke-RestMethod "$researchBase/tasks/$researchTaskId" -Headers $researchHeaders
    if ($researchDetail.task.state -in @('completed','failed','rejected','cancelled','uncertain','waiting')) { break }
    Start-Sleep -Milliseconds 500
} while ((Get-Date) -lt $researchDeadline)
$researchDetail | ConvertTo-Json -Depth 12
```

Submit any one of these next, then repeat the inspection/approval/result block:

```powershell
$researchTaskId = Submit-ResearchTask 'remotive_jobs' @{ query = 'DevOps'; limit = 3 }

$researchBoard = Read-Host 'Known Greenhouse public board ID from the employer careers page'
$researchTaskId = Submit-ResearchTask 'greenhouse_jobs' @{ board = $researchBoard; limit = 3 }

$researchBoard = Read-Host 'Known Lever public site ID from the employer careers page'
$researchTaskId = Submit-ResearchTask 'lever_jobs' @{ board = $researchBoard; limit = 3 }

$researchTaskId = Submit-ResearchTask 'job_search' @{ query = 'DevOps'; limit = 3 }
```

For aggregate employer coverage, configure `GREENHOUSE_BOARDS`/`LEVER_BOARDS`
as JSON maps in the server terminal before restarting it. An empty map makes
aggregate job search skip that provider; the dedicated tools still accept IDs.
To isolate Wikipedia, set `$env:SEARCH_PROVIDER_PRIORITY = '["wikipedia"]'`
before starting the server. To test cache behavior, repeat exactly the same
approved query and inspect `cached`/timestamps. Do not intentionally hammer APIs
to test rate limits; mocked tests cover those conditions.

Run the automated suite and lint from the project directory:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests scripts
.\.venv\Scripts\python.exe -m pip check
```
