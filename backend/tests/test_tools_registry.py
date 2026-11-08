"""Tests for nih.tools.registry.

Where this sits in the flow:
    Verifies M5's future binding point: every public tool function across the
    seven domain modules is registered, with a usable description and args
    model.
"""

from __future__ import annotations

import inspect

import pytest
from pydantic import BaseModel

from nih.tools import alarms, changes, context, impact, network, topology, transport
from nih.tools.registry import TOOL_REGISTRY, get_tool, list_tools

_DOMAIN_MODULES = [network, transport, alarms, changes, topology, context, impact]


def _public_tool_function_names() -> set[str]:
    """Every top-level, non-underscore function across the seven domain modules."""
    names: set[str] = set()
    for module in _DOMAIN_MODULES:
        for name, obj in inspect.getmembers(module, inspect.isfunction):
            if not name.startswith("_") and obj.__module__ == module.__name__:
                names.add(name)
    return names


def test_registry_covers_every_public_tool_function() -> None:
    """Every public domain-tool function has exactly one registry entry."""
    registered = {spec.name for spec in TOOL_REGISTRY}
    assert registered == _public_tool_function_names()


def test_every_tool_spec_has_a_nonempty_description_and_args_model() -> None:
    """Each spec is usable for LLM tool-calling: named, described, and typed."""
    for spec in list_tools():
        assert spec.name
        assert len(spec.description) > 20
        assert issubclass(spec.args_model, BaseModel)
        assert callable(spec.handler)


def test_get_tool_returns_matching_spec() -> None:
    """Looking up a known tool name returns its ToolSpec."""
    spec = get_tool("get_sw_footprint")
    assert spec.handler is changes.get_sw_footprint


def test_get_tool_raises_for_unknown_name() -> None:
    """An unknown tool name raises KeyError, not a silent None."""
    with pytest.raises(KeyError, match="unknown tool"):
        get_tool("not_a_real_tool")
