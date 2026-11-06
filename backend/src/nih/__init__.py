"""Network Intelligence Hub backend package.

Where this sits in the flow:
    Databricks gold tables -> [nih package: tools, rag, agents] -> nih.api (FastAPI)
    -> frontend portal / Power BI.

What it does:
    Hosts the FastAPI service, the LangGraph multi-agent root-cause-analysis (RCA)
    graph, the as_of-safe data access and tool layer, the knowledge-base RAG
    pipeline, and the demo replay clock for the Network Intelligence Hub.

Key domain notes:
    - Every data access path must honour an `as_of` timestamp (see nih.replay) so
      the demo can safely replay historical incidents without leaking future data.
    - See docs/02_architecture.md in the repo root for the full component design.
"""
