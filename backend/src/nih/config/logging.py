"""Structured logging setup used across the Network Intelligence Hub backend.

Where this sits in the flow:
    nih.config.settings (log level) -> [this module] -> every module that calls
    `logging.getLogger(__name__)` (nih.tools, nih.agents, nih.api, ...).

What it does:
    Configures the root logger once, with a readable format that includes the
    logger name and level, so agent traces and tool calls are easy to follow in
    the console during a demo.

Key domain notes:
    - Per the coding-standards skill, the codebase never uses `print`; every
      module logs via its own `logging.getLogger(__name__)`.
"""

from __future__ import annotations

import logging

_LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(level: str = "INFO") -> None:
    """Configure the root logger for the whole application.

    Call this once, at process startup (e.g. in `nih.api.main`), before any
    other module logs.

    Args:
        level: Python logging level name, e.g. "DEBUG", "INFO", "WARNING".
    """
    logging.basicConfig(
        level=level.upper(),
        format=_LOG_FORMAT,
        datefmt=_DATE_FORMAT,
    )
