import asyncio
import json
import logging
import time
import uuid

from app.core.models import Context, TaskCreate
from app.tools.basic import MemoryArgs, ReportArgs

log = logging.getLogger(__name__)
HELP = """Send an instruction to create a task. AI disclosure and external writes require approval.
/start /help — this help
/status /health /usage /tasks
/report [days] — local activity report
/approve TASK_ID /reject TASK_ID /cancel TASK_ID
/schedule — list; /schedule delete ID; /schedule <natural-language request>
/memory view [query]
/memory set KIND KEY VALUE
/memory delete KIND KEY
/grant EMAIL USES HOURS — authorize bounded recurring sends to that exact recipient
/revoke GRANT_ID
/stop /resume — emergency stop
Upload a PDF or UTF-8 text file to store it locally. Uploads are not sent to AI automatically.
"""


class Telegram:
    def __init__(self, service):
        self.s = service
        self.base = "https://api.telegram.org/bot" + service.settings.telegram_token.get_secret_value()
        self.task = None

    async def api(self, method, payload):
        response = await self.s.client.post(self.base + "/" + method, json=payload, timeout=40)
        response.raise_for_status()
        result = response.json()
        if not result.get("ok"):
            raise ValueError("Telegram API rejected request")
        return result["result"]

    async def send(self, owner, text, approval=None):
        if not owner.startswith("tg:"):
            return
        user_id = int(owner[3:])
        if user_id not in self.s.settings.telegram_users:
            return
        # Do not truncate approval arguments; send all chunks before rendering buttons.
        chunks = [text[i:i+3500] for i in range(0, len(text), 3500)] or [""]
        for index, chunk in enumerate(chunks):
            payload = {"chat_id": user_id, "text": chunk}
            if approval and index == len(chunks)-1:
                payload["reply_markup"] = {"inline_keyboard": [[
                    {"text": "Approve", "callback_data": "approve:" + approval},
                    {"text": "Reject", "callback_data": "reject:" + approval}]]}
            await self.api("sendMessage", payload)

    def start(self):
        if self.s.settings.telegram_token.get_secret_value():
            self.task = asyncio.create_task(self.poll())

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def poll(self):
        while True:
            try:
                updates = await self.api("getUpdates", {"offset": self.s.store.setting("telegram_offset", 0),
                    "timeout": 25, "allowed_updates": ["message", "callback_query"]})
                for update in updates:
                    await self.handle(update)
                    self.s.store.set_setting("telegram_offset", update["update_id"]+1)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("Telegram polling failed; retrying without logging request secrets")
                await asyncio.sleep(5)

    async def handle(self, update):
        callback = update.get("callback_query")
        message = callback.get("message", {}) if callback else update.get("message", {})
        sender = callback.get("from", {}) if callback else message.get("from", {})
        user_id = sender.get("id")
        if user_id not in self.s.settings.telegram_users or message.get("chat", {}).get("type") != "private":
            return
        if message.get("chat", {}).get("id") != user_id:
            return
        owner = "tg:" + str(user_id)
        # Telegram redelivery is at least once. Claim before acting; an interrupted command
        # is visible in audit and must be retried by the user, never sent twice automatically.
        key = "telegram_handled:" + str(update["update_id"])
        if self.s.store.setting(key, False):
            return
        self.s.store.set_setting(key, True)
        try:
            if callback:
                verb, task_id = callback.get("data", "").split(":", 1)
                if verb not in {"approve", "reject"}:
                    raise ValueError("Unknown approval action")
                self.s.controller.resolve(task_id, verb == "approve", owner)
                await self.api("answerCallbackQuery", {"callback_query_id": callback["id"], "text": "Recorded"})
                return
            if "document" in message:
                await self.upload(owner, message["document"])
                return
            text = message.get("text", "").strip()
            if not text:
                return
            answer = await self.command(owner, text, update["update_id"])
            if answer:
                await self.send(owner, answer)
        except (ValueError, KeyError, TypeError):
            await self.send(owner, "Request could not be processed. Check command arguments, task ownership and /help.")
        except Exception:
            log.warning("Telegram command failed")
            await self.send(owner, "Request failed. Inspect /tasks before retrying an action.")

    async def command(self, owner, text, update_id):
        parts = text.split(maxsplit=1)
        command, arg = parts[0].split("@")[0], parts[1] if len(parts) == 2 else ""
        if command in {"/help", "/start"}:
            return HELP
        if command == "/health":
            return "Database reachable; worker " + ("running" if not self.s.controller.worker.done() else "stopped")
        if command == "/status":
            return json.dumps({"stopped": self.s.store.setting("emergency_stop", False),
                               "providers": self.s.providers.configured()})
        if command == "/usage":
            return json.dumps(self.s.store.query("SELECT * FROM usage ORDER BY day DESC LIMIT 9"))
        if command == "/tasks":
            return json.dumps(self.s.store.query("SELECT id,state,result FROM tasks WHERE owner=? "
                                                "ORDER BY created DESC LIMIT 10", (owner,)), ensure_ascii=False)
        if command in {"/approve", "/reject", "/cancel"}:
            if command == "/cancel":
                self.s.controller.cancel(arg, owner)
            else:
                self.s.controller.resolve(arg, command == "/approve", owner)
            return "Task " + arg + ": " + self.s.store.task(arg, owner)["state"]
        if command in {"/stop", "/resume"}:
            stopped = command == "/stop"
            self.s.store.set_setting("emergency_stop", stopped)
            if stopped and self.s.controller.active_id:
                self.s.controller.cancel(self.s.controller.active_id)
            self.s.controller.wakeup.set()
            self.s.store.audit(owner, "emergency_stop", {"stopped": stopped})
            return "Emergency stop " + ("active" if stopped else "cleared")
        if command == "/report":
            result = await self.s.registry.get("activity_report").run(
                Context(owner=owner, task_id="manual", step=0), ReportArgs(days=int(arg or 1)))
            return json.dumps(result.data, ensure_ascii=False)
        if command == "/memory":
            args = arg.split(maxsplit=3)
            if not args or args[0] == "view":
                request = MemoryArgs(query=" ".join(args[1:]))
            else:
                request = MemoryArgs(operation=args[0], kind=args[1], key=args[2], value=args[3] if len(args)>3 else "")
            result = await self.s.registry.get("memory").run(Context(owner=owner, task_id="manual", step=0), request)
            return json.dumps(result.data, ensure_ascii=False)
        if command == "/schedule":
            if not arg:
                return json.dumps(self.s.store.query("SELECT * FROM schedules WHERE owner=?", (owner,)))
            if arg.startswith("delete "):
                self.s.store.execute("DELETE FROM schedules WHERE id=? AND owner=?", (arg[7:].strip(), owner))
                return "Schedule removed if owned by you."
            text = "Create a recurring schedule using timezone " + self.s.settings.timezone + ": " + arg
        elif command == "/grant":
            from app.api.routes import GrantRequest
            address, uses, hours = arg.split()
            grant = GrantRequest(recipient=address, uses=int(uses), hours=int(hours))
            grant_id = uuid.uuid4().hex
            self.s.store.execute("INSERT INTO grants VALUES (?,?,?,?,?)",
                (grant_id, owner, grant.recipient, time.time()+grant.hours*3600, grant.uses))
            self.s.store.audit(owner, "grant_created", {"grant": grant_id})
            return "Recurring email authorization created: " + grant_id
        elif command == "/revoke":
            self.s.store.execute("DELETE FROM grants WHERE id=? AND owner=?", (arg, owner))
            return "Grant revoked if owned by you."
        elif command.startswith("/"):
            return HELP
        task_id = self.s.controller.submit(owner, TaskCreate(instruction=text), "telegram:" + str(update_id))
        return "Task created: " + task_id

    async def upload(self, owner, document):
        if document.get("file_size", self.s.settings.max_upload_bytes+1) > self.s.settings.max_upload_bytes:
            raise ValueError("File too large")
        original = document.get("file_name", "")
        suffix = ".pdf" if original.lower().endswith(".pdf") else ".txt" if original.lower().endswith(".txt") else None
        if not suffix:
            raise ValueError("Only PDF and text uploads supported")
        metadata = await self.api("getFile", {"file_id": document["file_id"]})
        path = metadata["file_path"]
        if ".." in path or path.startswith("/"):
            raise ValueError("Invalid Telegram file path")
        url = "https://api.telegram.org/file/bot" + self.s.settings.telegram_token.get_secret_value() + "/" + path
        content = bytearray()
        async with self.s.client.stream("GET", url, timeout=30) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > self.s.settings.max_upload_bytes:
                    raise ValueError("File too large")
        if suffix == ".pdf" and not content.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF header")
        name = self.s.files.write(owner, uuid.uuid4().hex + suffix, bytes(content))
        await self.send(owner, "Stored locally as " + name + ". Use this filename in your request.")
