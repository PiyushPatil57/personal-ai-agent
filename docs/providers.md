# AI and search setup

1. Create a Groq API key in your own account and select a model that supports chat
   completions with JSON-object output. Set `GROQ_KEY` and `GROQ_MODEL`.
2. Optionally create a Gemini API key in Google AI Studio. Set `GEMINI_KEY` and
   `GEMINI_MODEL`. Leave billing disabled for the zero-cost requirement.
3. Optionally set `OPENROUTER_KEY` and an explicit `OPENROUTER_MODEL` ending in
   `:free`. Paid model IDs and the generic automatic router are rejected.
4. Check free-tier eligibility, account spending controls, and current model limits
   in each provider dashboard. Only then set `FREE_TIER_CONFIRMED=true`.
5. Choose `PROVIDER_PRIORITY` as a JSON list. Empty keys are skipped.

Requests use the fixed official OpenAI-compatible endpoints. JSON is validated
locally with Pydantic; malformed output cannot become a tool invocation. Two
attempts maximum per provider handle transient HTTP failures, followed by the next
configured provider. A short exponential delay is used for 408/429/5xx responses.
Authentication, model and JSON validation errors move directly to the next provider.
Provider calls are serialized and spaced by `PROVIDER_INTERVAL`.

`DAILY_REQUESTS` and `DAILY_TOKENS` apply per provider per UTC day. Each attempt
reserves UTF-8 request bytes plus an output allowance before transmission; this is
deliberately conservative and is not the model's tokenizer. Actual reported token
usage is recorded separately. Failed requests retain their reservations. Task
reservations persist across approval pauses and restarts. These local limits do
not discover your real provider quota or billing configuration. Quota exhaustion
fails gracefully and never silently selects a paid model.

The default model names are starting values, not availability guarantees. Replace
retired/unavailable models in `.env`; never enable a paid tier to bypass exhaustion.
Provider availability is not required for health/readiness or deterministic tools.

References:

- [Groq OpenAI compatibility](https://console.groq.com/docs/openai)
- [Groq JSON/structured output support](https://console.groq.com/docs/structured-outputs)
- [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)
- [OpenRouter free-model information](https://openrouter.ai/collections/free-models/)

## Search

`SEARCH_PROVIDER_PRIORITY` controls `web_search` independently of AI provider
priority. Defaults: Brave (when configured), DDGS (when explicitly enabled),
Wikipedia. Missing/disabled providers, empty results, errors and cooldowns fall
through in order. Wikipedia remains encyclopedia-only and is never a job fallback.
Install `requirements-research.lock.txt` and set `DDGS_ENABLED=true` to opt in to
the pinned `ddgs` package. No search key is needed for DDGS or Wikipedia.

Brave remains optional: set `BRAVE_KEY` only for an account with zero-spend controls,
then `BRAVE_FREE_TIER_CONFIRMED=true`. Failed requests also consume the local
`BRAVE_MONTHLY_REQUESTS` budget (default 100 per UTC month). A cache hit does not.
The app cannot inspect account billing; leave Brave disabled if its current plan
is unsuitable. [Brave account documentation](https://api-dashboard.search.brave.com/documentation/quickstart)

Public Greenhouse, Lever and Remotive job APIs require no credentials. Configure
known employer board IDs rather than guessing them. See [research setup](research.md)
for configuration, source restrictions, provenance and live test commands.

Queries and URLs can disclose private information. Model-proposed search and web
fetch arguments require review before transmission. Robots rules, public-IP
validation and response limits apply to webpage extraction. No CAPTCHA bypass,
authenticated scraping, headless browser, login automation or anti-bot evasion is
implemented. Website terms still require human review; robots.txt is not a license.
