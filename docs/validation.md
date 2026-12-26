# Validation record

Validated on 2026-12-24 using Windows and Python 3.12.0 in a project-local virtual
environment. The checked dependency versions are recorded in the runtime and
development lock files. No real account credentials were supplied.

## Executed checks

| Check | Observed result |
| --- | --- |
| `python -m pytest -q` | **35 passed**, one upstream TestClient deprecation warning |
| `python -m ruff check app tests scripts` | All checks passed |
| `python -m pip check` | No broken requirements found |
| `python scripts/smoke.py` | Deterministic task completed; 20 registered tools in default configuration |
| Idle resource sample | About **61.5 MB RSS**, 0.0% sampled single-core CPU over two seconds |
| `python scripts/http_smoke.py` | Real Uvicorn process: unauthenticated request rejected, readiness passed, task completed over loopback HTTP |
| `python scripts/smoke.py --network` | Live `https://example.com/` fetch returned HTTP 200 and title `Example Domain` through public-IP pinning/TLS and robots checking |

The resource sample is a short measurement with optional connectors disabled;
it is not a sustained performance benchmark or a guarantee for every host. The
default virtual environment and generated databases are excluded from the ZIP.
The HTTP smoke helper terminates its temporary process tree; normal lifespan
cleanup is separately exercised by in-process API tests. Linux signal handling
and container shutdown have not been tested on this Windows host.

The current Starlette TestClient warns that its HTTPX adapter is deprecated in
favor of `httpx2`. Runtime HTTP calls still use the requested HTTPX library. The
warning does not fail these tests and is not silently filtered.

## Automated coverage

- Authentication, health/readiness, body size limits and persistent emergency stop.
- Full task creation → pending approval → approved tool → completed result → memory deletion.
- Owner isolation, Telegram allowlisting/group rejection and update deduplication.
- Separate consent before AI instructions and private tool-result disclosures.
- Tool step limits, dependency enforcement, active cancellation and uncertain writes.
- Restart behavior that refuses to replay an interrupted tool call.
- Provider fallback, 429 backoff, daily reservation enforcement and disabled free-tier configuration.
- File traversal and cross-owner access rejection; mixed/public/private DNS checks.
- Pinned network destination, TLS hostname extension, private redirect rejection and robots denial.
- Persistent/coalesced schedules, overlap prevention, timezone conversion and exact recurring read approval.
- Explainable skill matching and **real PDF parsing** of a generated text fixture in the parser subprocess.
- Mocked Gmail send/read-back, original attachment bytes, duplicate suppression and daily send limits.
- Encrypted credential persistence, mocked Google token refresh and owner isolation.
- Sheets read-back mismatch rejection and optional connector disablement.

## Not live-tested

Groq, Gemini, OpenRouter, Brave, Telegram Bot API, Google browser OAuth consent,
Gmail delivery, Drive operations, Sheets creation/update, Calendar events, GitHub
authentication and Docker status/restart need your own configured accounts or
host resources. Mocked tests validate local request/control behavior; they do not
prove current external model availability, account scopes, quota, delivery or
provider acceptance. Windows/WSL2 integration, non-root containers and long-running
scheduled workloads also require deployment validation.

No repository was published, no application email was sent, no calendar was
changed, no Docker container was restarted, and no paid service was enabled during
implementation. Optional integrations remain off in the supplied template.

## Reproduce

```bash
python -m pip install -r requirements-dev.lock.txt
python -m pytest -q
python -m ruff check app tests scripts
python -m pip check
python scripts/smoke.py
python scripts/http_smoke.py
# Explicit public read-only network check:
python scripts/smoke.py --network
python scripts/package.py
```

Before a real rollout, configure credentials using the setup documents and run a
small manual workflow for each enabled integration. Review approval payloads and
remote receipts. The application source is implemented; authenticated external
acceptance testing is a separate, currently unverified step.
# Research extension validation — 2026-12-25

Baseline before the research changes: **35 passed**. Final full suite: **73 passed**
(38 new research cases), on the project's Python 3.12 Windows virtual environment.
`python -m ruff check app tests scripts` passed; `python -m pip check` reported
no broken requirements. The existing Starlette TestClient/httpx deprecation warning
remains; it is unrelated to research and is not a failed test.

Research tests mock external APIs and cover normalization, unknown fields,
availability evidence, deduplication, default preferences, owner-scoped caching,
cache expiry/size limits, persisted pacing, Brave budgets, provider fallback,
EU Lever routes, malformed responses, missing optional DDGS dependencies,
timeouts, cancellation, challenge refusal, Retry-After seconds/dates, DNS pinning,
private redirects, exact external approval and owner checks. An approved job task
completes through the controller without changing the SQLite schema or existing
settings. All original tests still pass, including Telegram/private-data controls.

No live research queries or real-account integration calls were performed for
this extension. Optional DDGS dependencies were installed in the project virtual
environment for adapter tests. The actual `.env` was not edited or printed.
See [the change report](research-change-report.md) for modified files, and
[PowerShell live tests](research.md#powershell-live-testing) for exact commands.

