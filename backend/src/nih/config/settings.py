"""Application settings for the Network Intelligence Hub backend.

Where this sits in the flow:
    Environment variables / .env -> [this module] -> every other nih subpackage
    (nih.data picks the backend, nih.agents picks the LLM, nih.api reports
    non-secret config on /health).

What it does:
    Defines the single `Settings` source of truth via pydantic-settings, and a
    cached `get_settings()` accessor so the rest of the codebase never reads
    `os.environ` directly.

Key domain notes:
    - Secrets (tokens, API keys) are typed as `SecretStr` so they never render in
      logs, tracebacks, or `repr()` output by accident.
    - The replay default `as_of` is the hero-incident cutoff used throughout the
      demo (see docs/01_plan.md): 30 Oct 2026, 19:15 local time.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Replay default: the hero-incident (INC-1016) detection cutoff used across every
# demo scenario unless a specific replay scenario overrides it. See
# docs/01_plan.md and .claude/skills/verizon-rca-project-context/SKILL.md.
DEFAULT_REPLAY_AS_OF = "2026-10-30T19:15:00"


class AppEnv(StrEnum):
    """Deployment environment the service is running in."""

    LOCAL = "local"
    DEV = "dev"
    DEMO = "demo"


class DataBackend(StrEnum):
    """Which data source nih.data reads from."""

    DATABRICKS = "databricks"
    DUCKDB = "duckdb"


class LLMProvider(StrEnum):
    """Which LLM provider nih.agents calls (kept swappable per CLAUDE.md)."""

    OPENAI = "openai"


class Settings(BaseSettings):
    """Typed, validated application configuration.

    All fields are sourced from environment variables (or a local, gitignored
    `.env` file) with the prefix `NIH_`. See `.env.example` at the repo root for
    every variable name and a placeholder value.
    """

    model_config = SettingsConfigDict(
        env_prefix="NIH_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- App ---
    app_name: str = Field(
        default="Network Intelligence Hub",
        description="Display name reported on /health and in logs.",
    )
    app_env: AppEnv = Field(
        default=AppEnv.LOCAL,
        description="Deployment environment: local, dev, or demo.",
    )
    log_level: str = Field(
        default="INFO",
        description="Python logging level name, e.g. DEBUG, INFO, WARNING.",
    )

    # --- Data backend ---
    data_backend: DataBackend = Field(
        default=DataBackend.DUCKDB,
        description="Which data source nih.data reads from: databricks or duckdb.",
    )
    databricks_host: str | None = Field(
        default=None,
        description="Databricks workspace hostname, e.g. adb-xxxx.azuredatabricks.net.",
    )
    databricks_http_path: str | None = Field(
        default=None,
        description="SQL warehouse HTTP path, e.g. /sql/1.0/warehouses/xxxx.",
    )
    databricks_token: SecretStr | None = Field(
        default=None,
        description="Databricks personal access token (secret; never logged).",
    )
    databricks_catalog: str = Field(
        default="nih_gold",
        description="Unity Catalog catalog/schema the backend queries by default.",
    )

    # --- LLM ---
    llm_provider: LLMProvider = Field(
        default=LLMProvider.OPENAI,
        description="LLM provider used by nih.agents (swappable per CLAUDE.md).",
    )
    llm_model: str = Field(
        default="gpt-4o-mini",
        description="Model name passed to the configured LLM provider.",
    )
    llm_api_key: SecretStr | None = Field(
        default=None,
        description="API key for the configured LLM provider (secret; never logged).",
    )
    embedding_model: str = Field(
        default="text-embedding-3-small",
        description="Embedding model used by nih.rag for the knowledge vault index.",
    )

    # --- Power BI ---
    powerbi_tenant_id: str | None = Field(
        default=None,
        description="Entra ID (Azure AD) tenant id used for Power BI embed auth.",
    )
    powerbi_client_id: str | None = Field(
        default=None,
        description="Entra ID app registration client id for Power BI embed auth.",
    )
    powerbi_workspace_id: str | None = Field(
        default=None,
        description="Power BI workspace (group) id that hosts the embedded report.",
    )
    powerbi_report_id: str | None = Field(
        default=None,
        description="Power BI report id embedded in the portal's BI dashboard page.",
    )

    # --- Replay ---
    replay_default_as_of: str = Field(
        default=DEFAULT_REPLAY_AS_OF,
        description=(
            "Default replay clock timestamp (ISO 8601, local time) used when no "
            "scenario-specific as_of is supplied."
        ),
    )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide `Settings` instance.

    Cached so the environment/`.env` file is parsed once per process. Tests that
    need different settings should construct `Settings(...)` directly rather than
    mutating the cache.

    Returns:
        The validated application `Settings`.
    """
    return Settings()
