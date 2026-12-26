from pathlib import Path
import re
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    data_dir: Path = Path("data")
    api_token: SecretStr = SecretStr("")
    telegram_token: SecretStr = SecretStr("")
    telegram_users: list[int] = []
    timezone: str = "Asia/Kolkata"
    provider_priority: list[str] = ["groq", "gemini", "openrouter"]
    free_tier_confirmed: bool = False
    groq_key: SecretStr = SecretStr("")
    groq_model: str = "llama-3.3-70b-versatile"
    gemini_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-2.5-flash"
    openrouter_key: SecretStr = SecretStr("")
    openrouter_model: str = ""
    daily_tokens: int = Field(200000, ge=1000)
    daily_requests: int = Field(40, ge=1)
    provider_interval: float = Field(3, ge=0)
    max_steps: int = Field(12, ge=1, le=50)
    task_tokens: int = Field(100000, ge=1000)
    task_timeout: int = Field(300, ge=10, le=3600)
    tool_timeout: int = Field(40, ge=1, le=120)
    max_pending_tasks: int = Field(100, ge=1, le=10000)
    max_upload_bytes: int = Field(5_000_000, ge=1000, le=20_000_000)
    google_enabled: bool = False
    google_token_key: SecretStr = SecretStr("")
    brave_key: SecretStr = SecretStr("")
    brave_free_tier_confirmed: bool = False
    brave_monthly_requests: int = Field(100, ge=1, le=1000)
    search_provider_priority: list[str] = ["brave", "ddgs", "wikipedia"]
    ddgs_enabled: bool = False
    research_timeout: float = Field(8, ge=1, le=30)
    research_interval: float = Field(2, ge=1, le=3600)
    research_cache_ttl: int = Field(900, ge=0, le=86400)
    research_cache_entries: int = Field(64, ge=1, le=256)
    research_cache_bytes: int = Field(8_000_000, ge=10000, le=32_000_000)
    research_block_cooldown: int = Field(3600, ge=60, le=86400)
    job_provider_priority: list[str] = ["greenhouse", "lever", "remotive"]
    greenhouse_boards: dict[str, str] = {}
    lever_boards: dict[str, str] = {}
    lever_region: str = "global"
    remotive_interval: int = Field(21600, ge=21600, le=604800)
    github_token: SecretStr = SecretStr("")
    docker_containers: list[str] = []
    docker_enabled: bool = False
    log_files: list[str] = []
    job_roles: list[str] = ["DevOps", "AWS DevOps", "CloudOps", "SRE", "Infrastructure", "Platform"]
    job_locations: list[str] = ["Mumbai", "Navi Mumbai", "Thane", "Pune", "Remote India"]
    job_max_experience: int = 4
    job_salary_lpa: str = "10-12"
    job_notice_days: int = 90
    job_min_match: int = Field(60, ge=0, le=100)
    applications_per_day: int = Field(20, ge=1, le=20)

    @model_validator(mode="after")
    def validate_settings(self):
        ZoneInfo(self.timezone)
        for names, allowed in ((self.search_provider_priority, {"brave", "ddgs", "wikipedia"}),
                               (self.job_provider_priority, {"greenhouse", "lever", "remotive"})):
            if not names or len(names) != len(set(names)) or set(names) - allowed:
                raise ValueError("Research priorities must be nonempty, unique known providers")
        if self.lever_region not in {"global", "eu"}:
            raise ValueError("LEVER_REGION must be global or eu")
        for boards in (self.greenhouse_boards, self.lever_boards):
            if len(boards) > 5 or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", b) for b in boards):
                raise ValueError("Configure at most five valid board identifiers per provider")
        if len(self.api_token.get_secret_value()) < 32 or self.api_token.get_secret_value().startswith("REPLACE_"):
            raise ValueError("API_TOKEN must be a random value of at least 32 characters")
        if self.telegram_token.get_secret_value() and not self.telegram_users:
            raise ValueError("TELEGRAM_USERS must contain at least one authorized user ID")
        if set(self.provider_priority) - {"groq", "gemini", "openrouter"}:
            raise ValueError("Unknown provider")
        if self.openrouter_key.get_secret_value() and not self.openrouter_model.endswith(":free"):
            raise ValueError("OpenRouter requires an explicit :free model")
        if self.google_enabled and not self.google_token_key.get_secret_value():
            raise ValueError("GOOGLE_TOKEN_KEY is required")
        return self
