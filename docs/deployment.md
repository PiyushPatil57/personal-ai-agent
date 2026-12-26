# Deployment contract

| Item | Value |
| --- | --- |
| Python | 3.12 |
| ASGI application | `app.main:app` |
| Working directory | Repository root `personal-ai-agent/` |
| Startup | `python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --no-access-log` |
| Port | TCP 8000 (bind localhost for host-only use) |
| Liveness | Authenticated `GET /health`, returns only `{"status":"ok"}` |
| Readiness | Authenticated `GET /ready`, checks database and worker availability |
| Management authentication | `Authorization: Bearer <API_TOKEN>` on every endpoint |
| Metrics | Authenticated `GET /metrics`, Prometheus text format |
| Persistent root | `DATA_DIR`, default `./data` |
| Database | `DATA_DIR/agent.sqlite3` plus WAL/SHM sidecars |
| Uploads/reports | `DATA_DIR/files/<owner-hash>/` |
| OAuth credentials | `DATA_DIR/credentials/<owner-hash>.enc` |
| Process lock | `DATA_DIR/service.lock` |

The process requires write access only to its data directory and temporary process
resources. It can run as a non-root UID. Keep the application code and secrets
read-only at runtime where practical. Inject environment variables rather than
copying `.env` into an image. Run a single replica and one Uvicorn worker; the
file lock intentionally rejects another instance using the same data directory.
Use a local SQLite-capable filesystem; avoid an actively synchronized OneDrive
or network data volume for production SQLite WAL files.

All variables and defaults are in `.env.example`. Only `API_TOKEN` is mandatory
for startup. Credentials for optional providers/Telegram/Google/search/Docker
are not needed for local deterministic operation. Set `DATA_DIR` to your mounted
persistent directory. `GOOGLE_TOKEN_KEY` must survive a restart but should not be
stored alongside the encrypted credential backup without independent protection.

The application opens outbound HTTPS to explicitly configured services and
approved public pages. No external service is contacted by the idle app unless
Telegram polling, a scheduled task or a user task requires it. Proxy environment
variables are ignored (`trust_env=False`) to avoid proxy-based SSRF bypasses.
Configure a deployment egress policy if you need a stronger network boundary.

On SIGINT/SIGTERM, Uvicorn ends the lifespan: scheduling stops, Telegram polling
is cancelled, the active worker is cancelled/checkpointed, HTTP clients close and
SQLite closes. Allow at least 15 seconds for termination. A killed PDF/Docker
subprocess is awaited. A remote write already accepted by a provider cannot be
undone by cancellation. Interrupted calls become `uncertain`; the service does
not automatically resend them after restart. Queued tasks and pending approvals
remain durable. Planning interrupted before a tool call can resume.

Migrations use `PRAGMA user_version` and run transactionally when the database is
opened. This release defines version 1. Newer unsupported schemas are rejected.
Schema initialization can be done with `python scripts/init_db.py`. The tool
extension guide explains how to add future migrations. Backups/restores, deployment
configuration and production observability are the operator's responsibility.

Public probes are not exposed: configure your health checker with the bearer
header. Readiness does not imply an AI provider has available quota. Inspect
`/status` and `/usage` for configuration and quota consumption. Metrics contain
task-state counts and emergency-stop state, without task text or PII.

Docker monitoring is off by default. When explicitly enabled on a trusted host,
the application invokes only fixed `docker inspect`/`docker restart` argument
lists for exact allowlisted container names. It never accepts shell text, Docker
flags, exec commands or SSH targets. Do not mount the Docker socket into the agent
container. A containerized agent can leave these tools disabled; host-side Docker
access is an optional deployment mode and still carries host daemon privileges.
