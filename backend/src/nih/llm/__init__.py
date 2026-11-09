"""LLM/embedding client construction (chat model + embedder), provider-swappable.

Where this sits in the flow:
    nih.config.settings (llm_provider, azure_openai_*) -> [nih.llm.factory] ->
    nih.rag (embeddings, M4) and nih.agents (chat model, M5).

What it does:
    Provides get_chat_model()/get_embedder(): the only place that branches on
    LLMProvider. Every caller depends on a LangChain chat model interface or
    the small Embedder protocol, never on a provider-specific class directly.
"""

from __future__ import annotations
