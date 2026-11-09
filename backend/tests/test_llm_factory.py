"""Tests for nih.llm.factory (no network: client construction only).

Where this sits in the flow:
    Verifies get_chat_model()/get_embedder() branch correctly on
    Settings.llm_provider and pass deployment names (not llm_model/
    embedding_model) on the Azure path. Also verifies
    check_llm_reachable()'s branching and failure handling against fake
    async clients (ASK2) -- never a real network call.
"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_openai import AzureChatOpenAI, AzureOpenAIEmbeddings, ChatOpenAI, OpenAIEmbeddings

from nih.config.settings import Settings
from nih.llm import factory
from nih.llm.factory import check_llm_reachable, get_chat_model, get_embedder


def _azure_settings() -> Settings:
    return Settings(
        _env_file=None,
        llm_provider="azure_openai",
        llm_api_key="fake-key",
        azure_openai_endpoint="https://example.openai.azure.com/",
        azure_openai_api_version="2025-01-01-preview",
        azure_openai_chat_deployment="gpt-5-mini",
        azure_openai_embedding_deployment="text-embedding-3-small",
    )


def _openai_settings() -> Settings:
    return Settings(
        _env_file=None,
        llm_provider="openai",
        llm_api_key="fake-key",
        llm_model="gpt-4o-mini",
        embedding_model="text-embedding-3-small",
    )


def test_get_chat_model_azure_uses_deployment_name() -> None:
    """On the Azure path, the chat deployment name is used, not llm_model."""
    model = get_chat_model(_azure_settings())

    assert isinstance(model, AzureChatOpenAI)
    assert model.deployment_name == "gpt-5-mini"
    assert model.azure_endpoint == "https://example.openai.azure.com/"


def test_get_chat_model_openai_uses_llm_model() -> None:
    """On the plain openai.com path, llm_model is the model name."""
    model = get_chat_model(_openai_settings())

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "gpt-4o-mini"


def test_get_embedder_azure_uses_deployment_name() -> None:
    """On the Azure path, the embedding deployment name is used, not embedding_model."""
    embedder = get_embedder(_azure_settings())

    assert isinstance(embedder._embeddings, AzureOpenAIEmbeddings)  # noqa: SLF001
    assert embedder._embeddings.deployment == "text-embedding-3-small"  # noqa: SLF001


def test_get_embedder_openai_uses_embedding_model() -> None:
    """On the plain openai.com path, embedding_model is the model name."""
    embedder = get_embedder(_openai_settings())

    assert isinstance(embedder._embeddings, OpenAIEmbeddings)  # noqa: SLF001
    assert embedder._embeddings.model == "text-embedding-3-small"  # noqa: SLF001


def test_embedder_protocol_shape() -> None:
    """get_embedder's result exposes a single embed(texts) -> list[list[float]] method."""
    embedder = get_embedder(_openai_settings())

    assert hasattr(embedder, "embed")
    assert callable(embedder.embed)


class _FakeModels:
    """A fake `client.models` whose `.list()` either succeeds or raises."""

    def __init__(self, should_fail: bool) -> None:
        self._should_fail = should_fail

    async def list(self) -> list[object]:
        if self._should_fail:
            raise RuntimeError("401 Unauthorized")
        return []


class _FakeAsyncClient:
    """A fake `openai.AsyncOpenAI`/`AsyncAzureOpenAI` double -- no real network call."""

    def __init__(self, should_fail: bool = False) -> None:
        self.models = _FakeModels(should_fail)


async def test_check_llm_reachable_false_when_no_key_configured() -> None:
    """No `llm_api_key` at all is reported unreachable without attempting a client call."""
    settings = Settings(_env_file=None, llm_provider="openai", llm_api_key=None)

    assert await check_llm_reachable(settings) is False


async def test_check_llm_reachable_true_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """A successful `models.list()` call reports reachable."""
    monkeypatch.setattr(
        factory, "AsyncOpenAI", lambda **_kwargs: _FakeAsyncClient(should_fail=False)
    )

    assert await check_llm_reachable(_openai_settings()) is True


async def test_check_llm_reachable_false_on_client_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any client exception (auth failure, network error, timeout) degrades to False."""
    monkeypatch.setattr(
        factory, "AsyncOpenAI", lambda **_kwargs: _FakeAsyncClient(should_fail=True)
    )

    assert await check_llm_reachable(_openai_settings()) is False


async def test_check_llm_reachable_uses_the_azure_client_on_the_azure_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On the Azure path, the Azure client (not the plain OpenAI client) is used."""
    captured: dict[str, Any] = {}

    def _fake_azure_client(**kwargs: Any) -> _FakeAsyncClient:
        captured.update(kwargs)
        return _FakeAsyncClient(should_fail=False)

    monkeypatch.setattr(factory, "AsyncAzureOpenAI", _fake_azure_client)
    monkeypatch.setattr(
        factory,
        "AsyncOpenAI",
        lambda **_kwargs: pytest.fail("should not use the plain OpenAI client"),
    )

    assert await check_llm_reachable(_azure_settings()) is True
    assert captured["azure_endpoint"] == "https://example.openai.azure.com/"
