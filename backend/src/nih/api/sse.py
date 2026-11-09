"""Shared Server-Sent Events constants for every streaming API router.

Where this sits in the flow:
    [this module] -> nih.api.routers.rca / nih.api.routers.ask (every
    `EventSourceResponse(..., sep=SSE_LINE_SEPARATOR)` call site).

What it does:
    Carries `SSE_LINE_SEPARATOR`, the one line-ending value every SSE stream
    in this API must use, so it can never drift between routers.
"""

from __future__ import annotations

# sse-starlette defaults to "\r\n" line separators; our browser parser
# (frontend/src/lib/sse.ts) splits events on "\n\n". Use plain "\n" so a
# CRLF pair can never be split across network chunks (bug seen 9 Nov).
SSE_LINE_SEPARATOR = "\n"
