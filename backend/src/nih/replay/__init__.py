"""Replay clock: demo-safe `as_of` time management.

Where this sits in the flow:
    nih.config (default as_of) -> [nih.replay] -> nih.tools / nih.data
    (every query filtered to as_of) and the frontend Replay/Settings page.

What it does:
    Will track the "current demo time" (`as_of`) and expose it so every tool call
    and Power BI DirectQuery visual stays consistent with the same replay instant,
    preventing any future-data leakage during a demo run.

Key domain notes:
    - Default as_of is the primary-scenario incident replay cutoff (2026-10-30T19:15:00 local).
    - Implemented starting in M6 (FastAPI backend: replay clock endpoint).
"""
