# Architecture and decisions

One Python 3.12 process owns FastAPI, Telegram long polling, a bounded task worker
and APScheduler. Run exactly one Uvicorn worker. SQLite WAL persists tasks, steps,
approvals, schedules, memory, usage reservations and audit events. No broker, local
model, Docker socket or unrestricted command runner is required.

An instruction becomes a durable task. The controller asks a configured provider
for a validated JSON decision containing a short public plan and either one tool
call or a final answer. Each call may depend on successful previous step IDs.
Results are stored before the next decision. Deterministic tools bypass reasoning
through the direct-task API. Step, elapsed-time, output and token limits bound work.

Provider requests use HTTPX against fixed Groq, Gemini and OpenRouter endpoints.
Daily reservations are committed before network calls, including failed attempts.
Free-tier account configuration is required; the application cannot inspect a
provider's billing contract. OpenRouter accepts only explicit :free model IDs.

Every task needs explicit consent before its instruction is sent to an external
model. Private tool results need separate consent before disclosure. External data
is labelled untrusted. Prompt text is not a security boundary: tool schemas, file
confinement, network address checks, per-call approval and fixed API routes enforce
permissions independently. External writes are checkpointed before dispatch. On
restart an interrupted write is marked uncertain, never automatically replayed.

Pending approvals store the exact arguments. Approval applies only to that call.
Telegram users are individually allowlisted and can access only their own tasks,
memories and files. The bearer-authenticated management API is an administrator
interface and can inspect all records. Schedules default to requiring approval on
each sensitive action. Explicit bounded recurring Gmail grants are optional.

SQLite stores simple JSON schedule definitions, not pickled jobs. APScheduler
ticks once per 15 seconds; due slots are atomically claimed with unique task keys.
Missed occurrences coalesce to one run, overlapping unfinished runs are skipped.
Shutdown stops admission, cancels workers, persists interruptions and closes clients.

Phase order: (1) providers/controller/memory/API/Telegram; (2) network/research and
schedules; (3) Google and career; (4) DevOps, hardening and integration tests.
Optional connectors are registered only when configured. Browser automation is
omitted until a concrete permitted workflow needs it.

## Research engine

`ResearchIO` serializes on-demand requests, reserves provider intervals in the
existing SQLite settings table, and keeps a bounded in-memory LRU/TTL cache.
There is no migration, new daemon or scheduled refresh. Search caches are scoped
to the controller owner; public job-feed snapshots may be shared because queries
are filtered locally. Restart discards snapshots but retains cooldowns and budgets.
Remotive may consequently remain unavailable until its next six-hour window.

`Research` normalizes general search and falls back in configured order.
`JobResearch` reads only fixed public Greenhouse/Lever/Remotive routes, filters
locally, and records field provenance and availability evidence. All entry points
use the existing registry/controller approval path; private-result consent and
Telegram ownership remain unchanged. Returned data remains untrusted.

DDGS's DuckDuckGo engine runs in `asyncio.to_thread` with an instance-local request
override bridged to the existing asynchronous `PublicWeb.read`. Its default
network client is never constructed. Robots checks, public DNS validation, pinned
connections, TLS hostname validation and response limits therefore apply to DDGS.
Only one HTML search page is requested, with no library backend switching or
retry. Job parsing also runs in a thread. APIs use asynchronous `PublicWeb.raw`
with bounded bodies, fixed hosts and redirects refused. DDGS internals are pinned
and covered by a transport-isolation test; review the adapter before upgrading.
