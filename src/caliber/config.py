"""Caliber configuration.

Two separate things live here:

* ``Settings``  - infrastructure settings (databases, URLs, tracing). Read from
  the environment / ``.env``. Same for every run on this machine.
* ``RunConfig`` - the settings that decide how the agent *behaves* (model,
  thinking mode, prompt version...). Recorded with every result. The app builds
  one from ``Settings.run_config()``; the eval harness builds its own explicitly,
  so an eval run never depends on whatever happens to be set in your shell.
"""

from datetime import datetime
from functools import lru_cache

from pydantic import BaseModel, ConfigDict, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class RunConfig(BaseModel):
    """Everything that determines agent behaviour. Immutable once created."""

    # Pydantic reserves the "model_" prefix; we want a field called model_name.
    model_config = ConfigDict(frozen=True, protected_namespaces=())

    model_name: str = "qwen3:4b"  # qwen3:4b to iterate, qwen3:8b for full-flow tests
    thinking_mode: bool = False  # Qwen3 thinking off by default (baseline)
    temperature: float = 0.0  # low/zero for evals
    prompt_version: str = "v0"  # folder under agent/prompts/
    max_steps: int = 8  # cap on agent loop iterations
    frozen_now: datetime | None = None  # None = the real clock; set it to freeze "today" (tests and evals do)
    timezone: str = "UTC"
    num_ctx: int = 8192  # context window sent to Ollama; its small default can cut off the tool list


class Settings(BaseSettings):
    """Infrastructure settings, loaded from the environment and ``.env``."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds POSTGRES_* vars used only by Docker Compose
        protected_namespaces=(),
    )

    # --- Databases (three databases on one Postgres container) ---
    database_url: str  # app data
    eval_database_url: str  # eval data, never shared with the app
    checkpoint_database_url: str  # LangGraph checkpointer

    # --- Services ---
    ollama_base_url: str = "http://localhost:11434"
    mcp_server_url: str = "http://localhost:8001/mcp"  # where the agent finds the tool server
    mcp_host: str = "127.0.0.1"  # where the tool server listens
    mcp_port: int = 8001  # the eval harness starts its own instance on another port  # proposed; depends on transport choice
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_base_url: str = "http://localhost:8000"  # where the Streamlit UI finds the API
    enable_admin: bool = False  # enables POST /admin/reset (dev only)

    # --- Tracing ---
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "caliber-app"

    # --- Optional overrides for the run configuration ---
    # None means "use the default defined in RunConfig", so defaults live in one place.
    model_name: str | None = None
    thinking_mode: bool | None = None
    temperature: float | None = None
    prompt_version: str | None = None
    max_steps: int | None = None
    frozen_now: datetime | None = None
    timezone: str | None = None
    num_ctx: int | None = None

    def run_config(self) -> RunConfig:
        """Build the run configuration the *app* uses (env overrides + defaults)."""
        overrides = self.model_dump(include=set(RunConfig.model_fields), exclude_none=True)
        return RunConfig(**overrides)


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them."""
    return Settings()
