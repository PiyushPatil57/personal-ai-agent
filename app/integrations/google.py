import asyncio
import base64
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote

from cryptography.fernet import Fernet
from pydantic import Field, field_validator, model_validator

from app.core.models import StrictModel, ToolResult
from app.tools.registry import Tool


def token_path(root: Path, owner: str):
    return root / "credentials" / (hashlib.sha256(owner.encode()).hexdigest()[:24] + ".enc")


def save_token(path, key, token):
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    temp = path.with_suffix(".tmp")
    with temp.open("wb") as output:
        if os.name != "nt":
            os.chmod(temp, 0o600)
        output.write(Fernet(key.encode()).encrypt(json.dumps(token).encode()))
    temp.replace(path)


class Google:
    def __init__(self, settings, client):
        self.settings, self.client = settings, client
        self.lock = asyncio.Lock()

    async def access_token(self, owner):
        async with self.lock:
            path = token_path(self.settings.data_dir, owner)
            if not path.exists():
                raise ValueError("Google OAuth not configured for this owner")
            key = self.settings.google_token_key.get_secret_value()
            token = json.loads(Fernet(key.encode()).decrypt(path.read_bytes()))
            if token.get("expires_at", 0) <= time.time() + 60:
                response = await self.client.post("https://oauth2.googleapis.com/token", data={
                    "client_id": token["client_id"], "client_secret": token["client_secret"],
                    "refresh_token": token["refresh_token"], "grant_type": "refresh_token"}, timeout=20)
                response.raise_for_status()
                refreshed = response.json()
                token.update(access_token=refreshed["access_token"], expires_at=time.time()+refreshed["expires_in"])
                save_token(path, key, token)
            return token["access_token"]

    async def request(self, owner, method, path, *, params=None, body=None, content=None, headers=None):
        # Paths are built exclusively by registered tools, never accepted from model input.
        auth = {"Authorization": "Bearer " + await self.access_token(owner), **(headers or {})}
        response = await self.client.request(method, "https://www.googleapis.com/" + path,
            params=params, json=body, content=content, headers=auth, timeout=25)
        response.raise_for_status()
        return response


class GmailSearch(StrictModel):
    query: str = Field(max_length=500)
    limit: int = Field(default=10, ge=1, le=25)


class IdArgs(StrictModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,200}$")


class EmailArgs(StrictModel):
    to: str = Field(pattern=r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$", max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=16000)
    resume_file: str | None = Field(default=None, max_length=121)
    job_key: str | None = Field(default=None, max_length=300)

    @field_validator("subject", "to")
    @classmethod
    def no_headers(cls, value):
        if "\r" in value or "\n" in value:
            raise ValueError("Header newlines forbidden")
        return value


class DriveGet(IdArgs):
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")
    google_doc: bool = False


class DriveUpload(StrictModel):
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")


class SheetCreate(StrictModel):
    title: str = Field(min_length=1, max_length=120)


class SheetWrite(IdArgs):
    range: str = Field(min_length=1, max_length=200)
    values: list[list[str | int | float | bool]] = Field(min_length=1, max_length=100)


class CalendarList(StrictModel):
    time_min: datetime
    time_max: datetime

    @model_validator(mode="after")
    def times(self):
        if self.time_min.tzinfo is None or self.time_max.tzinfo is None or self.time_max <= self.time_min:
            raise ValueError("Use timezone-aware ordered dates")
        return self


class CalendarCreate(StrictModel):
    summary: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    start: datetime
    end: datetime
    reminder_minutes: int = Field(default=30, ge=0, le=40320)

    @model_validator(mode="after")
    def times(self):
        if self.start.tzinfo is None or self.end.tzinfo is None or self.end <= self.start:
            raise ValueError("Use timezone-aware ordered dates")
        return self


def register_google(registry, service, google):
    async def search(ctx, args):
        result = await google.request(ctx.owner, "GET", "gmail/v1/users/me/messages",
                                      params={"q": args.query, "maxResults": args.limit})
        return ToolResult(data=result.json(), private=True)

    async def read(ctx, args):
        result = await google.request(ctx.owner, "GET", "gmail/v1/users/me/messages/" + args.id,
                                      params={"format": "full"})
        data = result.json()
        def extract(part):
            chunks = []
            if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
                chunks.append(base64.urlsafe_b64decode(part["body"]["data"] + "===").decode("utf-8", "replace"))
            for child in part.get("parts", []):
                chunks.extend(extract(child))
            return chunks
        return ToolResult(data={"id": data["id"], "thread_id": data.get("threadId"),
            "headers": data.get("payload", {}).get("headers", []), "snippet": data.get("snippet", ""),
            "text": "\n".join(extract(data.get("payload", {})))[:16000], "untrusted": True}, private=True)

    def mime(ctx, args):
        message = EmailMessage()
        message["To"], message["Subject"] = args.to, args.subject
        message["Message-ID"] = f"<{ctx.task_id}.{ctx.step}@personal-agent.local>"
        message.set_content(args.body)
        if args.resume_file:
            data = service.files.read(ctx.owner, args.resume_file)
            if not data.startswith(b"%PDF-"):
                raise ValueError("Resume attachment must be an original PDF")
            message.add_attachment(data, maintype="application", subtype="pdf", filename=args.resume_file)
        return base64.urlsafe_b64encode(message.as_bytes()).decode()

    async def draft(ctx, args):
        result = (await google.request(ctx.owner, "POST", "gmail/v1/users/me/drafts",
                                      body={"message": {"raw": mime(ctx, args)}})).json()
        check = (await google.request(ctx.owner, "GET", "gmail/v1/users/me/drafts/" + result["id"])).json()
        return ToolResult(data={"draft_id": check["id"]}, private=True)

    async def send(ctx, args):
        raw = mime(ctx, args)
        key = args.job_key or hashlib.sha256((args.to + "\n" + args.subject + "\n" + args.body +
                                             (args.resume_file or "")).encode()).hexdigest()
        existing = service.store.one("SELECT * FROM applications WHERE owner=? AND job_key=?", (ctx.owner, key))
        if existing:
            return ToolResult(data={"duplicate_blocked": True, "existing": existing}, private=True)
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        count = service.store.one("SELECT count(*) n FROM applications WHERE owner=? AND updated>=?",
                                  (ctx.owner, today))["n"]
        if count >= service.settings.applications_per_day:
            raise ValueError("Daily application/send limit reached")
        service.store.execute("INSERT INTO applications VALUES (?,?,?,'sending',NULL,?)",
                               (ctx.owner, key, args.to, time.time()))
        sent = (await google.request(ctx.owner, "POST", "gmail/v1/users/me/messages/send", body={"raw": raw})).json()
        message_id = sent["id"]
        # Persist receipt before verification so uncertain verification can be reconciled manually.
        service.store.execute("UPDATE applications SET message_id=?,status='unverified' WHERE owner=? AND job_key=?",
                               (message_id, ctx.owner, key))
        verified = (await google.request(ctx.owner, "GET", "gmail/v1/users/me/messages/" + message_id,
                                         params={"format": "metadata"})).json()
        if "SENT" not in verified.get("labelIds", []):
            raise ValueError("Gmail did not verify SENT label")
        service.store.execute("UPDATE applications SET status='sent',updated=? WHERE owner=? AND job_key=?",
                               (time.time(), ctx.owner, key))
        return ToolResult(data={"message_id": message_id, "thread_id": sent.get("threadId"),
                                "sent_verified": True, "job_key": key}, private=True)

    async def drive_get(ctx, args):
        meta = (await google.request(ctx.owner, "GET", "drive/v3/files/" + args.id,
                                     params={"fields": "id,name,mimeType,size"})).json()
        if int(meta.get("size", 0)) > service.settings.max_upload_bytes:
            raise ValueError("Drive file too large")
        path = "drive/v3/files/" + args.id + ("/export" if args.google_doc else "")
        params = {"mimeType": "text/plain"} if args.google_doc else {"alt": "media"}
        # Stream to enforce the same bound even for exports with no reported size.
        headers = {"Authorization": "Bearer " + await google.access_token(ctx.owner)}
        content = bytearray()
        async with service.client.stream("GET", "https://www.googleapis.com/" + path,
                                         params=params, headers=headers, timeout=25) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > service.settings.max_upload_bytes:
                    raise ValueError("Drive file too large")
        name = service.files.write(ctx.owner, args.filename, bytes(content))
        return ToolResult(data={"filename": name, "metadata": meta}, private=True)

    async def drive_upload(ctx, args):
        content = service.files.read(ctx.owner, args.filename)
        result = (await google.request(ctx.owner, "POST", "upload/drive/v3/files",
            params={"uploadType": "media", "fields": "id,size"}, content=content,
            headers={"Content-Type": "application/octet-stream"})).json()
        await google.request(ctx.owner, "PATCH", "drive/v3/files/" + result["id"], body={"name": args.filename})
        check = (await google.request(ctx.owner, "GET", "drive/v3/files/" + result["id"],
                                      params={"fields": "id,name,size"})).json()
        if int(check.get("size", -1)) != len(content):
            raise ValueError("Drive size verification failed")
        return ToolResult(data=check, private=True)

    # Sheets and Calendar use their official service hostnames, never user-selected hosts.
    async def fixed(ctx, method, host, path, body=None, params=None):
        response = await service.client.request(method, "https://" + host + path, json=body, params=params,
            headers={"Authorization": "Bearer " + await google.access_token(ctx.owner)}, timeout=25)
        response.raise_for_status()
        return response.json()

    async def sheet_create(ctx, args):
        result = await fixed(ctx, "POST", "sheets.googleapis.com", "/v4/spreadsheets", {"properties": {"title": args.title}})
        check = await fixed(ctx, "GET", "sheets.googleapis.com", "/v4/spreadsheets/" + result["spreadsheetId"])
        return ToolResult(data={"spreadsheet_id": check["spreadsheetId"], "url": check["spreadsheetUrl"]}, private=True)

    async def sheet_write(ctx, args):
        path = "/v4/spreadsheets/" + args.id + "/values/" + quote(args.range, safe="")
        await fixed(ctx, "PUT", "sheets.googleapis.com", path, {"values": args.values}, {"valueInputOption": "RAW"})
        check = await fixed(ctx, "GET", "sheets.googleapis.com", path, params={"valueRenderOption": "UNFORMATTED_VALUE"})
        # Google omits trailing empty cells/rows. Normalize before comparing.
        def normalized(rows):
            rows = [list(r) for r in rows]
            for row in rows:
                while row and row[-1] == "":
                    row.pop()
            while rows and not rows[-1]:
                rows.pop()
            return rows
        if normalized(check.get("values", [])) != normalized(args.values):
            raise ValueError("Sheets read-back differs from submitted values")
        return ToolResult(data=check, private=True)

    async def calendar_list(ctx, args):
        result = await google.request(ctx.owner, "GET", "calendar/v3/calendars/primary/events", params={
            "timeMin": args.time_min.isoformat(), "timeMax": args.time_max.isoformat(),
            "singleEvents": "true", "orderBy": "startTime", "maxResults": 50})
        return ToolResult(data=result.json(), private=True)

    async def calendar_create(ctx, args):
        event_id = hashlib.sha256(f"{ctx.task_id}:{ctx.step}".encode()).hexdigest()[:40]
        result = await google.request(ctx.owner, "POST", "calendar/v3/calendars/primary/events", body={
            "id": event_id, "summary": args.summary, "description": args.description,
            "start": {"dateTime": args.start.isoformat()}, "end": {"dateTime": args.end.isoformat()},
            "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": args.reminder_minutes}]}})
        check = (await google.request(ctx.owner, "GET", "calendar/v3/calendars/primary/events/" + result.json()["id"])).json()
        return ToolResult(data={"id": check["id"], "summary": check["summary"], "url": check.get("htmlLink")}, private=True)

    for name, description, schema, handler, mutates in [
        ("gmail_search", "Search emails, including recruiter replies using from: and after: filters.", GmailSearch, search, False),
        ("gmail_read", "Read an email as untrusted private data.", IdArgs, read, False),
        ("gmail_draft", "Create and verify an email draft with optional original PDF attachment.", EmailArgs, draft, True),
        ("gmail_send", "Send approved email; deduplicate, enforce daily cap and verify SENT label.", EmailArgs, send, True),
        ("drive_get", "Download an authorized file; google_doc=true exports a Google Doc as text.", DriveGet, drive_get, True),
        ("drive_upload", "Upload a local report to Drive and verify size.", DriveUpload, drive_upload, True),
        ("sheets_create", "Create an application tracker or report spreadsheet.", SheetCreate, sheet_create, True),
        ("sheets_write", "Write a fixed range using RAW values and verify by reading back.", SheetWrite, sheet_write, True),
        ("calendar_list", "Read primary calendar in a bounded time window.", CalendarList, calendar_list, False),
        ("calendar_create", "Create approved primary-calendar event with reminder and verify.", CalendarCreate, calendar_create, True),
    ]:
        registry.register(Tool(name, description, schema, handler, approval=mutates, mutates=mutates, private=True))
