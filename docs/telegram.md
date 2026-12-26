# Telegram setup and usage

1. In Telegram, create a bot through the official `@BotFather` account and copy its
   bot token into `TELEGRAM_TOKEN` in `.env`.
2. Determine your numeric Telegram account ID using a method you trust. Set
   `TELEGRAM_USERS=[123456789]`, replacing the example. Never use a username as an
   authorization identifier. Multiple IDs are supported as trusted household users.
3. Start the service, open a private chat with your bot, and send `/start`.

The bot uses HTTPS `getUpdates` long polling; there is no inbound webhook or public
IP requirement. Use one running instance and remove any previously configured
webhook before enabling polling. Bot API reference:
[Telegram Bot API](https://core.telegram.org/bots/api).

Commands:

| Command | Example / meaning |
| --- | --- |
| `/start`, `/help` | Display help |
| `/status`, `/health` | Integration configuration, stop state and worker health |
| `/tasks` | Your latest ten tasks and outcomes |
| `/usage` | Shared provider usage counters |
| `/report 7` | Your local weekly activity and application report |
| `/approve ID`, `/reject ID` | Resolve the one pending approval for your task |
| `/cancel ID` | Stop work; in-flight tool outcomes may require inspection |
| `/memory view cloud` | Find matching memory records |
| `/memory set preference location Pune` | Create/update a memory |
| `/memory delete preference location` | Delete a memory |
| `/schedule` | List your schedules |
| `/schedule Every day at 8 AM research DevOps jobs` | Ask AI to propose a schedule |
| `/schedule delete ID` | Remove your schedule |
| `/grant recruiter@example.org 3 24` | Allow at most three sends to this recipient over 24 hours |
| `/revoke ID` | Remove a recurring email grant |
| `/stop`, `/resume` | Set/clear persistent global emergency stop |

Memory kinds: `profile`, `preference`, `long_term`, `goal`, `conversation`.
The sender's task, memory and file namespaces are isolated. All allowlisted users
can activate global stop and see shared usage counters. Use one user if you need
a strict single-owner deployment. The API bearer token is an administrator credential.

Uploads accept PDFs and UTF-8 `.txt` files up to `MAX_UPLOAD_BYTES` (5 MB default).
The bot assigns a random filename and returns it. Refer to that filename in later
instructions. PDF extraction supports text-based resumes, not scanned-image OCR.
File content stays local until you approve a provider disclosure or external send.

Review every approval chunk; buttons appear only on the final chunk so large
payloads are not silently truncated. The approved arguments are durable and
cannot be replaced by a later model decision. An approval to share a private
result with AI includes all configured fallback providers. Recurring email grants
authorize content and attachments to the exact recipient within count/time limits;
use them only for recipients you trust. A grant does not bypass daily send limits,
duplicate suppression, owner scoping or emergency stop.

Telegram itself is an external service: task text, reports and approvals sent to
your chat are processed by Telegram. External notifications are best-effort; API
task state remains authoritative if message delivery fails. Updates are claimed
before command execution to avoid repeated sends on redelivery; a process crash
at that boundary can require resubmitting the command after inspecting task state.
