"""FastAPI dependency providers for the data backend and chat model.

Where this sits in the flow:
    nih.data.factory / nih.llm.factory -> [this module] -> every router in
    nih.api.routers (`Depends(get_data_backend)` / `Depends(get_chat_model)`).

What it does:
    Thin `Depends`-friendly wrappers around the process-wide singletons, so
    tests can override them (`app.dependency_overrides`) with a DuckDB
    fixture backend / `ScriptedChatModel` without touching route code.
"""

from __future__ import annotations

from langchain_core.language_models.chat_models import BaseChatModel

from nih.data.base import DataBackend
from nih.data.factory import get_backend
from nih.llm.factory import get_chat_model


def get_data_backend() -> DataBackend:
    """Return the process-wide `DataBackend` (overridable in tests)."""
    return get_backend()


def get_default_chat_model() -> BaseChatModel:
    """Return the process-wide default chat model (overridable in tests)."""
    return get_chat_model()
