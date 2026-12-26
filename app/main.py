from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
from fastapi import FastAPI
from filelock import FileLock

from app.api.routes import make_router
from app.agents.career import register_career
from app.bot.telegram import Telegram
from app.config import Settings
from app.core.controller import Controller
from app.memory.store import Store
from app.providers.manager import ProviderManager
from app.scheduler.service import Scheduler, register_schedules
from app.security.files import Files
from app.security.logging import setup_logging
from app.security.network import PublicWeb
from app.security.middleware import BodyLimit
from app.tools.basic import register_basic, register_files
from app.tools.registry import Registry
from app.tools.research import Research, register_research
from app.tools.devops import register_devops


def create_app(settings: Settings | None = None):
    @asynccontextmanager
    async def lifespan(app):
        setup_logging()
        config = settings or Settings()
        config.data_dir.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(config.data_dir / "service.lock"))
        lock.acquire(timeout=0)
        store = Store(config.data_dir / "agent.sqlite3")
        client = httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False,
                                   limits=httpx.Limits(max_connections=10, max_keepalive_connections=5))
        # Pinning URLs to IPs must not reuse TLS connections across unrelated hosts
        # that happen to share that IP. A fresh connection validates each SNI name.
        web_client = httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False,
                                       limits=httpx.Limits(max_connections=5, max_keepalive_connections=0))
        registry = Registry()
        providers = ProviderManager(config, store, client)
        controller = Controller(config, store, providers, registry)
        scheduler = Scheduler(config, store, controller)
        files = Files(config.data_dir, config.max_upload_bytes)
        web = PublicWeb(web_client)
        research = Research(config, client, web, store)
        service = SimpleNamespace(settings=config, store=store, client=client, registry=registry,
                                  providers=providers, controller=controller, scheduler=scheduler,
                                  files=files, web=web, research=research)
        register_basic(registry, store)
        register_files(registry, files)
        register_research(registry, research)
        register_schedules(registry, scheduler)
        register_career(registry, service)
        register_devops(registry, service)
        if config.google_enabled:
            from app.integrations.google import Google, register_google
            register_google(registry, service, Google(config, client))
        bot = Telegram(service)
        controller.notify = bot.send
        app.state.service = service
        try:
            await controller.start()
            scheduler.start()
            bot.start()
            yield
        finally:
            scheduler.stop()
            await bot.stop()
            await controller.stop()
            await web_client.aclose()
            await client.aclose()
            store.close()
            lock.release()

    app = FastAPI(title="Personal AI Agent", version="0.1.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(make_router())
    app.add_middleware(BodyLimit)
    return app


app = create_app()
