"""Provider-swappable chat model and embedder construction.

Where this sits in the flow:
    nih.config.settings (llm_provider, azure_openai_*) -> [this module] ->
    nih.rag.retriever (get_embedder, M4), nih.agents (get_chat_model, M5),
    and nih.api.main (check_llm_reachable, GET /health, ASK2).

What it does:
    `get_chat_model()` and `get_embedder()` are the two functions that branch
    on `LLMProvider` to build a real LangChain client -- everything
    downstream depends on a `BaseChatModel` or the small `Embedder`
    protocol, never on `AzureChatOpenAI`/`ChatOpenAI`/`AzureOpenAIEmbeddings`/
    `OpenAIEmbeddings` directly, so swapping provider is a `Settings` change
    only. `check_llm_reachable()` is a third, unrelated function: a cheap,
    zero-token reachability probe for `GET /health` (never performs a chat
    completion, never leaks provider error text).

Key domain notes:
    - On Azure, the *deployment name* (azure_openai_chat_deployment /
      azure_openai_embedding_deployment) is what gets passed to the client,
      not llm_model/embedding_model -- those two fields are for the plain
      openai.com path only (see settings.py field docstrings).
    - `Embedder.embed` always returns one vector per input text, in order;
      callers (nih.rag) must not assume anything about vector normalisation.
    - Embedders are built with `check_embedding_ctx_length=False`: LangChain's
      default path estimates token counts via `tiktoken`, which downloads its
      BPE file from a third-party host on first use -- an avoidable runtime
      dependency this corpus doesn't need (every chunk is well under any
      model's context limit). Disabled, `embed_documents` sends texts to the
      embeddings endpoint directly, same as `scripts/check_openai_key.py`.
"""

from __future__ import annotations

import logging
from typing import Protocol

from langchain_openai import (
    AzureChatOpenAI,
    AzureOpenAIEmbeddings,
    ChatOpenAI,
    OpenAIEmbeddings,
)
from openai import AsyncAzureOpenAI, AsyncOpenAI

from nih.config.constants import (
    EMBEDDING_MAX_RETRIES,
    EMBEDDING_TIMEOUT_SECONDS,
    HEALTH_CHECK_TIMEOUT_SECONDS,
    LLM_MAX_RETRIES,
    LLM_TIMEOUT_SECONDS,
)
from nih.config.settings import LLMProvider, Settings, get_settings

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    """A text-embedding client, provider-agnostic."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed `texts`, returning one vector per input, in the same order."""
        ...


class _LangChainEmbedder:
    """Adapts a LangChain `Embeddings` object to the `Embedder` protocol."""

    def __init__(self, embeddings: AzureOpenAIEmbeddings | OpenAIEmbeddings) -> None:
        self._embeddings = embeddings

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed `texts` via the wrapped LangChain `Embeddings.embed_documents`."""
        return self._embeddings.embed_documents(texts)


def get_chat_model(
    settings: Settings | None = None, reasoning_effort: str | None = None
) -> AzureChatOpenAI | ChatOpenAI:
    """Build the configured chat model (M5's LangGraph agents).

    Args:
        settings: Application settings. Defaults to `get_settings()`.
        reasoning_effort: Optional `reasoning_effort` (e.g. "low"/"medium"/"high"),
            forwarded to the client only when given (verified: a genuine
            `BaseChatOpenAI` field, settable as a plain constructor kwarg on both
            `ChatOpenAI`/`AzureChatOpenAI`). Left unset by default -- only the
            hypothesis_ranker (M5-B, via `Settings.ranker_reasoning_effort`)
            passes this, and only for a reasoning-capable deployment.

    Returns:
        An `AzureChatOpenAI` when `settings.llm_provider` is `azure_openai`,
        otherwise a plain `ChatOpenAI`.
    """
    settings = settings or get_settings()

    if settings.llm_provider == LLMProvider.AZURE_OPENAI:
        return AzureChatOpenAI(
            azure_endpoint=settings.azure_openai_endpoint,
            azure_deployment=settings.azure_openai_chat_deployment,
            api_version=settings.azure_openai_api_version,
            api_key=settings.llm_api_key,
            max_retries=LLM_MAX_RETRIES,
            timeout=LLM_TIMEOUT_SECONDS,
            reasoning_effort=reasoning_effort,
        )
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        max_retries=LLM_MAX_RETRIES,
        timeout=LLM_TIMEOUT_SECONDS,
        reasoning_effort=reasoning_effort,
    )


def get_embedder(settings: Settings | None = None) -> Embedder:
    """Build the configured embedder (nih.rag's knowledge vault index).

    Args:
        settings: Application settings. Defaults to `get_settings()`.

    Returns:
        An `Embedder` backed by `AzureOpenAIEmbeddings` when
        `settings.llm_provider` is `azure_openai`, otherwise `OpenAIEmbeddings`.
    """
    settings = settings or get_settings()

    embeddings: AzureOpenAIEmbeddings | OpenAIEmbeddings
    if settings.llm_provider == LLMProvider.AZURE_OPENAI:
        embeddings = AzureOpenAIEmbeddings(
            azure_endpoint=settings.azure_openai_endpoint,
            azure_deployment=settings.azure_openai_embedding_deployment,
            api_version=settings.azure_openai_api_version,
            api_key=settings.llm_api_key,
            max_retries=EMBEDDING_MAX_RETRIES,
            timeout=EMBEDDING_TIMEOUT_SECONDS,
            check_embedding_ctx_length=False,
        )
    else:
        embeddings = OpenAIEmbeddings(
            model=settings.embedding_model,
            api_key=settings.llm_api_key,
            max_retries=EMBEDDING_MAX_RETRIES,
            timeout=EMBEDDING_TIMEOUT_SECONDS,
            check_embedding_ctx_length=False,
        )
    return _LangChainEmbedder(embeddings)


async def check_llm_reachable(settings: Settings | None = None) -> bool:
    """Cheap, no-token reachability probe for `GET /health`.

    Does not perform a chat completion (no token cost, no prompt/response in
    logs) -- just confirms the configured provider/key/endpoint accept an
    authenticated request within a short timeout. Uses the raw `openai` SDK
    client directly rather than `get_chat_model()`'s LangChain wrapper, which
    has no stable "just ping, don't generate" call.

    Args:
        settings: Application settings. Defaults to `get_settings()`.

    Returns:
        True if the configured provider answered an authenticated request
        within `HEALTH_CHECK_TIMEOUT_SECONDS`. False on a missing key, auth
        failure, network error, or timeout -- never raises, and never
        includes provider error text in its return value or logs (CLAUDE.md:
        `/health` must never leak secrets/provider identifiers).
    """
    settings = settings or get_settings()
    if settings.llm_api_key is None:
        return False
    try:
        client: AsyncAzureOpenAI | AsyncOpenAI
        if settings.llm_provider == LLMProvider.AZURE_OPENAI:
            if settings.azure_openai_endpoint is None:
                return False
            client = AsyncAzureOpenAI(
                azure_endpoint=settings.azure_openai_endpoint,
                api_version=settings.azure_openai_api_version,
                api_key=settings.llm_api_key.get_secret_value(),
                timeout=HEALTH_CHECK_TIMEOUT_SECONDS,
                max_retries=0,
            )
        else:
            client = AsyncOpenAI(
                api_key=settings.llm_api_key.get_secret_value(),
                timeout=HEALTH_CHECK_TIMEOUT_SECONDS,
                max_retries=0,
            )
        await client.models.list()
        return True
    except Exception:  # noqa: BLE001 - health probe must never raise or leak provider detail
        logger.warning("LLM reachability check failed")
        return False
