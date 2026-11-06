"""Application configuration: settings and logging setup.

Where this sits in the flow:
    Environment variables / .env -> [nih.config] -> every other nih subpackage.

What it does:
    Provides the single pydantic-settings `Settings` source of truth (data backend
    choice, Databricks connection, LLM provider, Power BI identifiers, replay
    default) and the one structured logging setup used across the service.

Key domain notes:
    - Secrets are typed as `SecretStr` and are never logged or printed.
    - `get_settings()` is cached; tests override it via dependency injection.
"""
