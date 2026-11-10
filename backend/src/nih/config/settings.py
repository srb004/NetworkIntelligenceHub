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
    - The replay default `as_of` is the primary-scenario incident cutoff used throughout the
      demo (see docs/01_plan.md): 30 Oct 2026, 19:15 local time.
    - `env_file` is resolved to absolute paths from this module's own location
      (`_REPO_ROOT`), not from the current working directory -- every `just`
      recipe `cd`s into `backend/` first, so a plain relative ".env" would
      silently never find the repo-root .env (M4 bugfix).
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root, resolved from this module's own file location -- NOT from the
# current working directory. Every `just` recipe does `cd backend && ...`
# before running Python, so a plain relative `env_file=".env"` (pydantic-
# settings' default resolution, relative to CWD) silently never finds the
# repo-root .env and settings fall back to field defaults with no error.
# parents: config -> nih -> src -> backend -> <repo root>.
_REPO_ROOT = Path(__file__).resolve().parents[4]

# Replay default: the primary-scenario incident (INC-1016) detection cutoff used across every
# demo scenario unless a specific replay scenario overrides it. See
# docs/01_plan.md and .claude/skills/verizon-rca-project-context/SKILL.md.
DEFAULT_REPLAY_AS_OF = "2026-10-30T19:15:00"

# Confirmed in databricks/databricks.yml: the Unity Catalog catalog shared
# across LatentView POCs, and the serverless SQL warehouse used by agents /
# Power BI from M3 onward.
DEFAULT_DATABRICKS_CATALOG = "dbx_migration_poc"
DEFAULT_DATABRICKS_WAREHOUSE_ID = "0419731c9b641b8d"
DEFAULT_DATABRICKS_PROFILE = "CD_Cluster"

# Every field typed `X | None` (optional): a blank/whitespace-only value here
# (e.g. a placeholder line left as `NIH_DATABRICKS_HOST=` in .env, rather
# than omitted) is treated as "unset", not as a real empty-string value --
# see Settings._blank_optional_strings_to_none. Deliberately excludes
# required-with-a-default fields like app_name/databricks_catalog, where an
# empty value would be a real misconfiguration, not a placeholder.
_BLANK_AS_NONE_FIELDS = (
    "databricks_host",
    "databricks_http_path",
    "databricks_token",
    "databricks_profile",
    "databricks_warehouse_id",
    "llm_api_key",
    "azure_openai_endpoint",
    "azure_openai_chat_deployment",
    "azure_openai_embedding_deployment",
    "powerbi_tenant_id",
    "powerbi_client_id",
    "powerbi_workspace_id",
    "powerbi_report_id",
    "powerbi_embed_url",
)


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
    AZURE_OPENAI = "azure_openai"


class Settings(BaseSettings):
    """Typed, validated application configuration.

    All fields are sourced from environment variables (or a local, gitignored
    `.env` file) with the prefix `NIH_`. See `.env.example` at the repo root for
    every variable name and a placeholder value.
    """

    model_config = SettingsConfigDict(
        env_prefix="NIH_",
        # Repo-root .env first, optional backend/.env second (later files
        # override earlier ones) -- both resolved absolutely from _REPO_ROOT
        # so loading works regardless of the process's CWD.
        env_file=(_REPO_ROOT / ".env", _REPO_ROOT / "backend" / ".env"),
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
        description=(
            "SQL warehouse HTTP path, e.g. /sql/1.0/warehouses/xxxx. Derived "
            "automatically from databricks_warehouse_id when left unset."
        ),
    )
    databricks_token: SecretStr | None = Field(
        default=None,
        description=(
            "Optional PAT fallback (secret; never logged). Prefer OAuth via "
            "databricks_profile -- this is only used when explicitly set."
        ),
    )
    databricks_catalog: str = Field(
        default=DEFAULT_DATABRICKS_CATALOG,
        description=(
            "Unity Catalog CATALOG name (shared across LatentView POCs). "
            "Per-area schema names (nih_gold, nih_silver, nih_reference) are "
            "resolved separately in nih.data.tables; nih_eval must never be "
            "reachable from this field or any tool."
        ),
    )
    databricks_profile: str | None = Field(
        default=DEFAULT_DATABRICKS_PROFILE,
        description=(
            "Databricks CLI OAuth profile name (~/.databrickscfg), used via "
            "databricks_sdk.core.Config(profile=...) as the credentials "
            "provider for databricks-sql-connector. Ignored when "
            "databricks_token is set."
        ),
    )
    databricks_warehouse_id: str | None = Field(
        default=DEFAULT_DATABRICKS_WAREHOUSE_ID,
        description=(
            "SQL warehouse id. Used to derive databricks_http_path when that "
            "field is not explicitly set."
        ),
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
    azure_openai_endpoint: str | None = Field(
        default=None,
        description=(
            "Azure OpenAI resource endpoint, e.g. https://xxxx.openai.azure.com/. "
            "Required when llm_provider is azure_openai."
        ),
    )
    azure_openai_api_version: str = Field(
        default="2025-01-01-preview",
        description="Azure OpenAI REST API version used for both chat and embedding calls.",
    )
    azure_openai_chat_deployment: str | None = Field(
        default=None,
        description=(
            "Azure OpenAI deployment name for chat completions (M5). On Azure, the "
            "deployment name is what gets passed as the model -- not llm_model."
        ),
    )
    azure_openai_embedding_deployment: str | None = Field(
        default=None,
        description=(
            "Azure OpenAI deployment name for embeddings (nih.rag). On Azure, the "
            "deployment name is what gets passed as the model -- not embedding_model."
        ),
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
    powerbi_embed_url: str | None = Field(
        default=None,
        description=(
            "Power BI 'secure embed' URL (PPU, presenter signs in with their own "
            "account -- no service-principal token minted by this backend). "
            "GET /api/powerbi/config returns this verbatim, or null if unset "
            "(M8 wires up the real report; M6 just plumbs the setting through)."
        ),
    )

    # --- Agents (nih.agents, M5) ---
    langsmith_tracing_enabled: bool = Field(
        default=False,
        description=(
            "Toggle LangSmith/LangChain tracing for the RCA agent graph. Off by "
            "default (CLAUDE.md: 'no data leaves except to Azure OpenAI')."
        ),
    )
    ranker_reasoning_effort: str | None = Field(
        default=None,
        description=(
            "Optional `reasoning_effort` (e.g. 'low'/'medium'/'high') passed only to "
            "the hypothesis_ranker's chat model (M5-B). Unset by default so a "
            "non-reasoning deployment (e.g. gpt-4o-mini) is unaffected -- only set "
            "this for a gpt-5-family/reasoning-model deployment."
        ),
    )
    llm_price_per_1k_input_tokens: float | None = Field(
        default=None,
        description=(
            "Optional $ price per 1,000 input tokens, for run_eval.py's cost report. "
            "Left unset by default -- published model pricing changes over time and "
            "is never hardcoded; token counts are always reported regardless."
        ),
    )
    llm_price_per_1k_output_tokens: float | None = Field(
        default=None,
        description="Optional $ price per 1,000 output tokens -- see llm_price_per_1k_input_tokens",
    )

    # --- Replay ---
    replay_default_as_of: str = Field(
        default=DEFAULT_REPLAY_AS_OF,
        description=(
            "Default replay clock timestamp (ISO 8601, local time) used when no "
            "scenario-specific as_of is supplied."
        ),
    )

    # --- Query cache (nih.data.cache) ---
    query_cache_enabled: bool = Field(
        default=True,
        description="Enable the in-process LRU query cache. Disable in tests.",
    )
    query_cache_maxsize: int = Field(
        default=256,
        description="Maximum number of distinct (backend, sql, params) entries cached.",
    )
    query_cache_ttl_seconds: float = Field(
        default=300.0,
        description="Seconds before a cached query result is considered stale.",
    )

    # --- Offline DuckDB fallback ---
    parquet_dir: Path = Field(
        default=Path("data/parquet"),
        description=(
            "Root directory for DuckDBBackend's parquet views and "
            "scripts/export_gold_parquet.py's output. Gitignored."
        ),
    )

    # --- Knowledge vault RAG (nih.rag) ---
    kb_index_dir: Path = Field(
        default=Path("data/kb"),
        description=(
            "Directory holding kb_chunks.parquet, scripts/build_kb_index.py's "
            "output and nih.rag.retriever's input. Gitignored."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _blank_optional_strings_to_none(cls, data: Any) -> Any:
        """Treat a blank/whitespace-only value in an optional field as unset.

        Runs before field validation/coercion, directly on the dict already
        merged from init kwargs + environment + `.env` -- so a placeholder
        line left as `NIH_DATABRICKS_HOST=` (blank, not omitted) behaves
        exactly like an omitted one, with no special-casing needed anywhere
        that reads these fields later (e.g. `_derive_databricks_http_path`
        below, or `DatabricksBackend`'s auth-path selection).

        Args:
            data: The raw merged settings data, or anything else (passed
                through unchanged -- pydantic-settings always calls this
                with a dict, but a "before" validator must handle any input).

        Returns:
            `data`, with every blank value in `_BLANK_AS_NONE_FIELDS` replaced
            by `None`.
        """
        if not isinstance(data, dict):
            return data
        for field_name in _BLANK_AS_NONE_FIELDS:
            value = data.get(field_name)
            if isinstance(value, str) and not value.strip():
                data[field_name] = None
        return data

    @model_validator(mode="after")
    def _derive_databricks_http_path(self) -> Settings:
        """Derive `databricks_http_path` from `databricks_warehouse_id` if unset.

        An explicitly configured `databricks_http_path` always wins -- this
        only fills in the common case where only the warehouse id is given.
        """
        if self.databricks_http_path is None and self.databricks_warehouse_id:
            self.databricks_http_path = f"/sql/1.0/warehouses/{self.databricks_warehouse_id}"
        return self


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
