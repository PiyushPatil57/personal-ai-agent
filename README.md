# Personal Autonomous AI Agent

A Python 3.12 personal assistant with bounded AI planning, modular tools, SQLite
memory, Telegram, research, recurring tasks, Google integrations, career tools and
read-only DevOps checks. Runs as one process with no local LLM, GPU, broker or vector
database. External writes require approval; optional integrations start disabled.

## Start locally

From this directory on Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
# Put that value in API_TOKEN in .env. Set provider/Telegram keys when ready.
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

WSL2 Ubuntu (install Python 3.12 and its venv package through your OS tooling):

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock.txt
test -f .env || cp .env.example .env
python -c 'import secrets; print(secrets.token_urlsafe(32))'
# Configure .env, then:
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

The API token is mandatory. No network integration is needed for local deterministic
tasks, memory commands and reports. Provider tasks need a valid free-tier key and
`FREE_TIER_CONFIRMED=true`. Model availability and free quotas change; configure a
currently supported model. An API key alone does not prove that billing is disabled.

## First deterministic task (no AI key)

PowerShell, using your API token:

```powershell
$agentHeaders = @{ Authorization = 'Bearer YOUR_API_TOKEN' }
Invoke-RestMethod http://127.0.0.1:8000/health -Headers $agentHeaders
$agentBody = '{"instruction":"Check local resource usage","direct":{"tool":"system_resources","arguments":{}}}'
$agentTask = Invoke-RestMethod http://127.0.0.1:8000/tasks -Method Post -Headers $agentHeaders -ContentType application/json -Body $agentBody
Invoke-RestMethod "http://127.0.0.1:8000/tasks/$($agentTask.id)" -Headers $agentHeaders
```

For natural language, submit `{"instruction":"Explain what you can help me do"}`.
The task waits for approval before sending the instruction to AI. Inspect
`GET /tasks/{id}` and then `POST /tasks/{id}/approve`. API callers can explicitly
authorize this disclosure with `allow_ai:true`. Private tool results get a separate
approval before entering an AI prompt. Direct tasks never need AI disclosure.

## Telegram

Follow [Telegram setup](docs/telegram.md). Send a normal message to create a task,
then review the exact approval payload and use the buttons or `/approve TASK_ID`.
Use `/help` for commands. `/stop` activates a persistent global emergency stop;
`/resume` clears it. Only private chats from allowlisted IDs are accepted.

## Included capabilities

| Area | Implementation |
| --- | --- |
| Agent | JSON decisions, tool discovery, dependencies on successful steps, budgets, cancellation, persistent checkpoints |
| AI | Groq, Gemini, optional free-only OpenRouter, fallback, bounded retry, rate spacing, durable daily reservations |
| Memory | Scoped profile/preferences/goals/history, substring retrieval, explicit view/update/delete |
| Research | Optional DDGS, optional Brave, Wikipedia; bounded cache, fallback, public-page/robots checks, citations and deduplication |
| Scheduling | Cron/interval schedules, timezone support, coalesced missed runs, overlap prevention, persistent next-run times |
| Google | OAuth Gmail reads/drafts/sends, original PDF attachments, Drive download/upload, Sheets creation/update, Calendar reads/events |
| Career | Greenhouse/Lever/Remotive job research, vacancy evidence, resume matching, public contacts, application drafts and tracking |
| DevOps | CPU/RAM/disk, public HTTP/DNS/TLS, GitHub Actions, allowlisted log counts, optional host Docker status/restart |
| Operations | Bearer APIs, Prometheus text metrics, metadata audit records, structured redacted logs, single-instance lock |

Application reports are available through `/report 1`, `/report 7`, the
`activity_report` tool, and recurring direct report schedules. Recruiter monitoring
uses `gmail_search`/`gmail_read` in a scheduled instruction; it is polling, not Gmail
push. Search results and match percentages are review aids, not verified job offers
or predictions of hiring outcomes.

## Zero-cost research

`web_search` uses `SEARCH_PROVIDER_PRIORITY`; the default preserves Brave first
when configured, then optional DDGS, then Wikipedia. DDGS is disabled by default.
To enable without changing your `.env`, install the optional lock and set process
environment variables before starting the existing server:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-research.lock.txt
$env:DDGS_ENABLED = 'true'
$env:SEARCH_PROVIDER_PRIORITY = '["ddgs","wikipedia"]'
```

`greenhouse_jobs`, `lever_jobs`, and `remotive_jobs` need no API keys.
`job_search` checks configured public employer boards and Remotive, then optional
web leads. Every external research tool retains the existing approval gate.
Missing job details stay null; `verified_active` means an employer API published
the posting at `checked_at`, not a promise that hiring remains open.

See [research configuration, limits and exact PowerShell live tests](docs/research.md).
No browser, local model, extra service, or paid dependency is added.

## Development and handoff

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.lock.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests scripts
.\.venv\Scripts\python.exe scripts/package.py
```

Runtime and development lock files pin transitive dependencies. `requirements.txt`
pins direct runtime dependencies. Database migrations run on startup; an explicit
initializer is also available: `python scripts/init_db.py`.

Read [architecture](docs/architecture.md), [deployment contract](docs/deployment.md),
[API examples](docs/api.md), [provider setup](docs/providers.md),
[Google OAuth](docs/google-oauth.md), [tool extensions](docs/tools.md),
[security and limitations](docs/security.md), and [validation](docs/validation.md).

Dockerfiles, Compose, CI/CD, infrastructure, deployment, monitoring and backups are
intentionally left to you as requested. Do not run multiple worker processes over
the same database. No public endpoint is needed for Telegram long polling.
