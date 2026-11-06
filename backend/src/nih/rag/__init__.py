"""Knowledge-vault retrieval-augmented generation (RAG).

Where this sits in the flow:
    knowledge_vault/ markdown docs -> embeddings + vector index (Databricks Vector
    Search or local Chroma) -> [nih.rag] -> knowledge_agent (nih.agents) and the
    Knowledge Base frontend page.

What it does:
    Will chunk and embed the knowledge vault, run similarity search, and return
    cited passages (document id, section) for grounding agent answers.

Key domain notes:
    - Implemented starting in M4 (knowledge vault RAG).
"""
