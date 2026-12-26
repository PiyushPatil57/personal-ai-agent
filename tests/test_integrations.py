import base64
import json
from email import policy
from email.parser import BytesParser
from types import SimpleNamespace

import httpx
import pytest
from cryptography.fernet import Fernet

from app.agents.career import Career, match
from app.bot.telegram import Telegram
from app.core.controller import Controller
from app.core.models import Context
from app.integrations.google import EmailArgs, Google, register_google, save_token, token_path
from app.memory.store import Store
from app.security.files import Files
from app.tools.registry import Registry


def test_explainable_matching_does_not_infer_unknowns():
    result = match("I use AWS, Docker and Linux", "AWS Kubernetes Docker Terraform")
    assert result["score"] == 50
    assert result["matched_skills"] == ["aws", "docker"]
    assert result["missing_skills"] == ["kubernetes", "terraform"]
    assert match("AWS", "A role with good communication")["score"] is None


async def test_gmail_send_verification_attachment_and_duplicates(config):
    store, registry = Store(config.data_dir / "test.db"), Registry()
    files = Files(config.data_dir, config.max_upload_bytes)
    files.write("alice", "resume.pdf", b"%PDF-original-bytes")
    service = SimpleNamespace(settings=config, store=store, files=files, client=None)
    sent_raw = []
    class FakeGoogle:
        async def request(self, owner, method, path, **kwargs):
            assert owner == "alice"
            if method == "POST":
                sent_raw.append(kwargs["body"]["raw"])
                return httpx.Response(200, json={"id": "123", "threadId": "thread"})
            return httpx.Response(200, json={"id": "123", "labelIds": ["SENT"]})
    register_google(registry, service, FakeGoogle())
    context = Context(owner="alice", task_id="test", step=1)
    args = EmailArgs(to="recruiter@example.org", subject="Application", body="Please review", resume_file="resume.pdf",
                     job_key="job-1")
    tool = registry.get("gmail_send")
    first = await tool.run(context, args)
    second = await tool.run(context, args)
    assert first.data["sent_verified"]
    assert second.data["duplicate_blocked"]
    assert len(sent_raw) == 1
    message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(sent_raw[0]))
    assert list(message.iter_attachments())[0].get_payload(decode=True) == b"%PDF-original-bytes"
    assert store.one("SELECT status FROM applications")["status"] == "sent"
    store.close()


async def test_gmail_daily_limit(config):
    import time
    config.applications_per_day = 1
    store, registry = Store(config.data_dir / "test.db"), Registry()
    store.execute("INSERT INTO applications VALUES ('alice','previous','x@example.org','sent','1',?)", (time.time(),))
    service = SimpleNamespace(settings=config, store=store, files=Files(config.data_dir, 10000), client=None)
    register_google(registry, service, None)
    with pytest.raises(ValueError, match="Daily"):
        await registry.get("gmail_send").run(Context(owner="alice", task_id="x", step=1),
            EmailArgs(to="x@example.org", subject="Hello", body="Hello", job_key="new"))
    store.close()


async def test_encrypted_oauth_refresh(config):
    import time
    key = Fernet.generate_key().decode()
    from pydantic import SecretStr
    config.google_token_key = SecretStr(key)
    token = {"access_token": "expired", "refresh_token": "refresh-secret", "expires_at": 0,
             "client_id": "client", "client_secret": "client-secret"}
    path = token_path(config.data_dir, "alice")
    save_token(path, key, token)
    assert b"refresh-secret" not in path.read_bytes()
    def handler(request):
        assert request.url.host == "oauth2.googleapis.com"
        return httpx.Response(200, json={"access_token": "fresh", "expires_in": 3600})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        google = Google(config, client)
        assert await google.access_token("alice") == "fresh"
        with pytest.raises(ValueError):
            await google.access_token("bob")
    saved = json.loads(Fernet(key.encode()).decrypt(path.read_bytes()))
    assert saved["expires_at"] > time.time()


async def test_telegram_owner_allowlist_and_group_rejection(config):
    config.telegram_users = [123]
    store, registry = Store(config.data_dir / "test.db"), Registry()
    controller = Controller(config, store, None, registry)
    service = SimpleNamespace(settings=config, store=store, controller=controller, client=None)
    bot = Telegram(service)
    messages = []
    async def send(owner, text, approval=None):
        messages.append((owner, text))
    bot.send = send
    for update_id, sender, chat_type in [(1, 999, "private"), (2, 123, "group"), (3, 123, "private")]:
        await bot.handle({"update_id": update_id, "message": {"from": {"id": sender},
            "chat": {"id": sender, "type": chat_type}, "text": "hello"}})
    assert len(messages) == 1
    assert store.one("SELECT owner FROM tasks")["owner"] == "tg:123"
    # Redelivery does not create a duplicate task.
    await bot.handle({"update_id": 3, "message": {"from": {"id": 123},
        "chat": {"id": 123, "type": "private"}, "text": "hello"}})
    assert len(store.query("SELECT * FROM tasks")) == 1
    store.close()


async def test_real_pdf_text_extraction(config):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    files = Files(config.data_dir, config.max_upload_bytes)
    path = files.path("alice", "resume.pdf")
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 50 700 Td (AWS Docker Linux - Internship 2025) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    career = Career(SimpleNamespace(files=files))
    result = await career.resume("alice", "resume.pdf")
    assert result["skills"] == ["aws", "docker", "linux"]
    assert "2025" in result["dated_experience_evidence"][0]


async def test_google_tools_are_disabled_by_default(config):
    from app.main import create_app
    app = create_app(config)
    async with app.router.lifespan_context(app):
        assert "gmail_send" not in app.state.service.registry.tools
        assert "docker_restart" not in app.state.service.registry.tools
        assert "resume_read" in app.state.service.registry.tools


async def test_sheets_readback_mismatch_fails(config):
    from app.integrations.google import SheetWrite
    async def token(owner):
        return "test-token"
    def handler(request):
        if request.method == "PUT":
            return httpx.Response(200, json={"updatedCells": 1})
        return httpx.Response(200, json={"values": [["wrong"]]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        service = SimpleNamespace(settings=config, client=client)
        registry = Registry()
        register_google(registry, service, SimpleNamespace(access_token=token))
        with pytest.raises(ValueError, match="read-back"):
            await registry.get("sheets_write").run(Context(owner="alice", task_id="test", step=1),
                                                   SheetWrite(id="sheet", range="A1", values=[["right"]]))
