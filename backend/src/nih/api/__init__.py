"""FastAPI application: REST + SSE endpoints for the portal and Power BI.

Where this sits in the flow:
    nih.agents / nih.tools / nih.replay -> [nih.api] -> frontend portal (Next.js)
    and Power BI embed config.

What it does:
    Exposes the HTTP surface of the service. Today this is just `GET /health`
    (see main.py); later milestones add `/incidents`, `/rca/run` (SSE stream),
    `/ask`, `/kb/search`, `/overview`, `/replay/clock`, and `/powerbi/config`
    (see docs/02_architecture.md).

Key domain notes:
    - Endpoints must never return data from qih_telecom_synthetic_v1/eval/.
"""
