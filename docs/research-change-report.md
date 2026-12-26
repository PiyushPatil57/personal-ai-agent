# Research extension handoff

Implemented an optional, on-demand research engine while retaining the existing
controller, exact-argument approvals, private-result disclosure, SQLite schema,
Telegram integration and career application tools. The actual `.env` was not
edited or printed; no API keys were exposed. No new background process was added.

## Files changed or added

| Files | Change |
| --- | --- |
| `app/config.py`, `.env.example` | Validated research configuration and documented defaults |
| `app/tools/research.py` | Provider priority, optional DDGS, Brave safeguards, Wikipedia, normalized results and diagnostics |
| `app/tools/research_io.py` (new) | Bounded cache, SQLite cooldowns, timeouts, Retry-After, protected DDGS adapter |
| `app/tools/jobs.py` (new) | Public Greenhouse/Lever/Remotive tools, filtering, deduplication and availability provenance |
| `app/agents/career.py` | Existing job search uses feeds then unverified web leads; retains default role/location preferences |
| `app/security/network.py` | Bounded API request options, protected headers and preserved robots HTTP errors for cooldowns |
| `tests/test_research.py` (new) | 38 mocked research test cases |
| `requirements-research.txt`, `requirements-research.lock.txt` (new) | Optional pinned DDGS dependency and complete runtime graph |
| `requirements-dev.txt`, `requirements-dev.lock.txt` | Include optional research dependencies for tests |
| `scripts/lock_dependencies.py` | Generate optional locks and resolve dependency extras |
| `scripts/package.py` | Include optional requirements in future source archives |
| `README.md` | Setup/capabilities; safe example-copy commands that preserve an existing `.env` |
| `docs/research.md` (new) | Configuration reference, provenance, limitations and exact PowerShell live tests |
| `docs/api.md`, `docs/providers.md`, `docs/tools.md` | API/tool/provider usage |
| `docs/architecture.md`, `docs/security.md` | Research data flow and security boundaries |
| `docs/validation.md`, `docs/research-change-report.md` (new report) | Test evidence and this handoff |

Base `requirements.txt` and `requirements.lock.txt` retain their existing pins.
The existing source ZIP was not overwritten. Running `scripts/package.py` later
will build a new archive containing these changes and exclude credentials/data.

## Configuration and dependencies

New settings: `DDGS_ENABLED`, `SEARCH_PROVIDER_PRIORITY`, `RESEARCH_TIMEOUT`,
`RESEARCH_INTERVAL`, `RESEARCH_CACHE_TTL`, `RESEARCH_CACHE_ENTRIES`,
`RESEARCH_CACHE_BYTES`, `RESEARCH_BLOCK_COOLDOWN`, `JOB_PROVIDER_PRIORITY`,
`GREENHOUSE_BOARDS`, `LEVER_BOARDS`, `LEVER_REGION`, `REMOTIVE_INTERVAL`.

DDGS remains disabled by default; it is pinned to 9.10.0 in the optional lock.
No paid API dependency is required. Brave remains optional with its existing
explicit zero-spend confirmation and monthly budget. Wikipedia remains available
for encyclopedia search and is excluded from job fallback. Employer board maps
default empty; dedicated tools still accept known public board IDs.

Defaults: eight-second provider timeout, two-second fetch spacing, 15-minute
cache, 64 entries/8 MB serialized payload, one-hour block cooldown. Remotive has
a non-reducible six-hour minimum interval and cache lifetime. SQLite persists
cooldowns without a schema migration. Full settings and examples are in
[research setup](research.md#configuration).

## Verification

- Before changes: **35 tests passed**.
- After changes: **73 tests passed**, including all 35 original tests.
- Ruff: **passed**.
- Dependency integrity (`pip check`): **passed**.
- One pre-existing Starlette TestClient/httpx deprecation warning remains.

All external research behavior was tested with mocks. No live vacancy or search
availability is claimed. A cancellation regression test caught and verified the
fix for a worker-thread publication race in the DDGS async bridge.

## Limitations and live testing

DDGS may be blocked or denied by robots rules; the engine falls back without
impersonation, challenge solving, proxy rotation or retry evasion. Its adapter
uses pinned engine APIs, so upgrading the package requires review and tests.
Lever coverage is capped at 100 postings per board. Remotive is delayed and is
not employer-verified. Employer jobs are verified only as published at the
recorded check time; cached vacancies can close later. Missing details remain
null and conservative extractors may miss disclosures in unusual wording.

Filters use literal matching. Cross-source duplicates with different application
URLs may remain. API response size and existing tool timeout limits can restrict
large boards. Restart discards the memory cache while retaining cooldowns;
Remotive can remain unavailable until its next allowed window. No stale results
are silently substituted after fetch failure.

Use the [exact PowerShell live-testing commands](research.md#powershell-live-testing)
to install the optional lock, start the existing server, securely provide your
API token, submit direct tasks, inspect/approve each external request and retrieve
results. Those commands do not overwrite `.env` or require an AI key.
