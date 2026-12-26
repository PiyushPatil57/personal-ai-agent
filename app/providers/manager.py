import asyncio
import json
import time
from datetime import datetime, timezone

import httpx

from app.core.models import Decision


class ProvidersUnavailable(RuntimeError):
    pass


ENDPOINTS = {
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}


class ProviderManager:
    def __init__(self, settings, store, client):
        self.settings, self.store, self.client = settings, store, client
        self.lock = asyncio.Lock()
        self.last = {}

    def configured(self):
        return [p for p in self.settings.provider_priority
                if getattr(self.settings, p + "_key").get_secret_value()]

    async def decide(self, messages, task_id):
        if not self.settings.free_tier_confirmed:
            raise ProvidersUnavailable("Confirm free-tier account configuration before enabling AI")
        # UTF-8 byte count is a deliberately conservative reservation, not a tokenizer.
        input_bound = len(json.dumps(messages, ensure_ascii=False).encode("utf-8")) + 512
        output_limit = 1400
        reserve = input_bound + output_limit
        async with self.lock:
            for provider in self.configured():
                for attempt in range(2):
                    task = self.store.task(task_id)
                    if task["tokens"] + reserve > self.settings.task_tokens:
                        raise ProvidersUnavailable("Task token budget exhausted")
                    day = datetime.now(timezone.utc).date().isoformat()
                    row = self.store.one("SELECT * FROM usage WHERE day=? AND provider=?", (day, provider))
                    if row and (row["requests"] >= self.settings.daily_requests or
                                row["reserved"] + reserve > self.settings.daily_tokens):
                        break
                    if reserve > self.settings.daily_tokens:
                        break
                    await asyncio.sleep(max(0, self.settings.provider_interval -
                                            (time.monotonic() - self.last.get(provider, 0))))
                    if self.store.setting("emergency_stop", False):
                        raise ProvidersUnavailable("Emergency stop is active")
                    self.store.execute("INSERT INTO usage VALUES (?,?,1,?,0) ON CONFLICT(day,provider) "
                                       "DO UPDATE SET requests=requests+1,reserved=reserved+excluded.reserved",
                                       (day, provider, reserve))
                    self.store.execute("UPDATE tasks SET tokens=tokens+? WHERE id=?", (reserve, task_id))
                    self.last[provider] = time.monotonic()
                    payload = {"model": getattr(self.settings, provider + "_model"), "messages": messages,
                               "max_tokens": output_limit, "response_format": {"type": "json_object"}}
                    try:
                        response = await self.client.post(
                            ENDPOINTS[provider], json=payload,
                            headers={"Authorization": "Bearer " +
                                     getattr(self.settings, provider + "_key").get_secret_value()}, timeout=45)
                        if response.status_code in (408, 429) or response.status_code >= 500:
                            if attempt == 0:
                                await asyncio.sleep(2 ** (attempt + 1))
                                continue
                            break
                        response.raise_for_status()
                        body = response.json()
                        actual = int(body.get("usage", {}).get("total_tokens", reserve))
                        self.store.execute("UPDATE usage SET actual=actual+? WHERE day=? AND provider=?",
                                           (actual, day, provider))
                        if actual > reserve:
                            self.store.execute("UPDATE usage SET reserved=reserved+? WHERE day=? AND provider=?",
                                               (actual-reserve, day, provider))
                            self.store.execute("UPDATE tasks SET tokens=tokens+? WHERE id=?",
                                               (actual-reserve, task_id))
                        return Decision.model_validate_json(body["choices"][0]["message"]["content"])
                    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
                        self.store.audit(task["owner"], "provider_failure", {"provider": provider})
                        break
            raise ProvidersUnavailable("No configured free provider is available or quota remains")
