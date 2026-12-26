# Management API and workflow examples

All routes require `Authorization: Bearer <API_TOKEN>`. This is an administrator
API; it can inspect/approve all task owners. New API tasks belong to `admin`.
Telegram tasks belong to `tg:<id>`. Input models reject unknown fields.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/health`, `/ready`, `/status` | Liveness, worker readiness, configuration summary |
| GET | `/tasks`, `/tasks/{id}` | Task list/detail, steps and approval payloads |
| POST | `/tasks` | Create a natural-language or deterministic task |
| POST | `/tasks/{id}/approve`, `/reject`, `/cancel` | Resolve approval or cancel |
| GET | `/usage`, `/metrics` | Provider reservations/actuals and Prometheus metrics |
| POST | `/stop` | `{"stopped":true}` or `false` |
| GET/POST | `/schedules` | List/create schedules |
| DELETE | `/schedules/{id}` | Remove a schedule |
| GET/PUT | `/memory` | Query or explicitly set/delete admin memory |
| POST | `/files/{name}` | Upload raw file bytes, scoped to admin |
| POST | `/grants` | Authorize bounded email sends to an exact recipient |
| DELETE | `/grants/{id}` | Revoke authorization |

Natural-language task:

```json
{"instruction":"Research Kubernetes learning resources and cite sources","allow_ai":true}
```

`allow_ai` explicitly consents to sending the instruction to configured providers,
including fallback providers. Without it, the instruction waits for approval. Tool
arguments with outside effects or disclosure wait for separate per-call approval.

Deterministic task:

```json
{"instruction":"Weekly report","direct":{"tool":"activity_report","arguments":{"days":7}}}
```

List schemas without AI:

```json
{"instruction":"Discover tools","direct":{"tool":"tools_discover","arguments":{"names":["gmail_send","job_match"]}}}
```

Tool names depend on configuration; unconfigured integrations are unavailable.
Inspect `/status` first. A direct call goes through the same validation/approval
controller as a model-selected call.

Fixed website monitoring, every 30 minutes, with explicit recurring permission:

```json
{
  "instruction":"Check my public website",
  "interval_minutes":30,
  "timezone":"Asia/Kolkata",
  "direct":{"tool":"http_health","arguments":{"url":"https://example.com/"}},
  "authorize_read_only":true
}
```

Post that to `/schedules`. `authorize_read_only` only accepts fixed HTTP/DNS/TLS,
system resource or activity-report calls. It cannot authorize email, file upload,
calendar writes or arbitrary tools. Natural-language schedules need an AI provider
to turn the text into this schema and then a human approval before persistence.

Daily research at 08:00:

```json
{"instruction":"Research DevOps jobs in Pune and summarize public listings","cron":"0 8 * * *","timezone":"Asia/Kolkata","allow_ai":true}
```

Weekly reports at Sunday 21:00 (APScheduler cron uses named weekdays; numeric 0
means Monday):

```json
{"instruction":"Weekly activity report","cron":"0 21 * * sun","timezone":"Asia/Kolkata","direct":{"tool":"activity_report","arguments":{"days":7}}}
```

Missed times coalesce to one execution; unfinished tasks prevent overlapping runs.
The scheduler ticks every 15 seconds. Long outages do not trigger a backlog burst.
Task-created schedules include the same schema in their exact approval payload.

Memory update (`PUT /memory`):

```json
{"operation":"set","kind":"preference","key":"location","value":"Pune"}
```

Memory delete uses `operation:"delete"`, the kind and key. Deleting a memory does
not erase the independent task/audit history or uploaded files. See retention
limitations in the security document.

Bounded send grant (`POST /grants`):

```json
{"recipient":"recruiter@example.org","uses":3,"hours":24}
```

Grants created through this endpoint apply to `admin`, not Telegram users. A grant
allows arbitrary email content/attachments to that exact recipient during its
lifetime, so review the workflow before creating it. Max 20 uses, max 168 hours.
Emergency stop overrides grants. User `/grant` commands create grants for that
Telegram owner. No model tool can create grants or clear emergency stop.

Task states: `queued`, `running`, `waiting`, `completed`, `failed`, `cancelled`,
`rejected`, `uncertain`. Always inspect steps and receipts. `completed` means the
controller finished; model-written narrative is not independent factual proof.
External action receipts and read-back checks are the evidence of execution.

## Deterministic research

No AI key is needed. For example, submit a direct task with
`{"tool":"remotive_jobs","arguments":{"query":"DevOps","limit":5}}`, or
`{"tool":"greenhouse_jobs","arguments":{"board":"KNOWN_BOARD_ID","limit":5}}`.
Use the existing task inspection and approval endpoints before any request leaves
the service. [Complete PowerShell commands](research.md#powershell-live-testing)
include setup, task creation, approval inspection and result retrieval.
