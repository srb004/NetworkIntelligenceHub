"""Tests for nih.llm.factory (no network: client construction only).

Where this sits in the flow:
    Verifies get_chat_model()/get_embedder() branch correctly on
    Settings.llm_provider and pass deployment names (not llm_model/
    embedding_model) on the Azure path.
"""

from __future__ import annotations

from langchain_openai import AzureChatOpenAI, AzureOpenAIEmbeddings, ChatOpenAI, OpenAIEmbeddings

from nih.config.settings import Settings
from nih.llm.factory import get_chat_model, get_embedder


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
