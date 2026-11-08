"""The "Ask the Network" approved query-template engine.

Where this sits in the flow:
    tools/queries/query_library.yaml (20 approved Q01-Q20 templates) ->
    [this module] -> nih.data.* (bound, read-only SQL) -> nih.tools.evidence.

What it does:
    Loads the version-controlled template library once, validates caller
    params against each template's typed pydantic schema, splices in the
    matching `nih.tools.asof` as_of rule(s) and table identifiers, runs the
    query through the same read-only backend every other tool uses, and
    returns a cited `Evidence` with `query_id` set.

Key domain notes:
    - This is the **only** SQL the "Ask the Network" path may ever run --
      there is no free-form SQL anywhere downstream of `query_library.yaml`.
      Every data *value* still goes through a `:name` bind parameter; the
      only text substitution is for fixed, non-user-controlled pieces (table
      identifiers resolved from `nih.data.tables.TABLE_MAP`, and as_of
      WHERE-fragments resolved from `nih.tools.asof`) -- the same
      identifier-vs-value distinction documented in `nih.data.base`.
    - `run_query_template` never raises for "no rows visible" (same
      `empty_result_with_warning` convention as every M3-A tool). It *does*
      let `pydantic.ValidationError`/`ValueError`/`QueryNotAllowedError`
      propagate -- an unknown template, an unknown/ill-typed/out-of-range
      param, or unsafe SQL are caller bugs, not "no data".
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, create_model

from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof, impact
from nih.tools.asof import AsOfFilter
from nih.tools.evidence import ToolResult, empty_result_with_warning, make_evidence

_YAML_PATH = Path(__file__).parent / "queries" / "query_library.yaml"

_TYPE_MAP: dict[str, Any] = {
    "str": str,
    "int": int,
    "float": float,
    "datetime": datetime,
    "list_str": list[str],
}

# The rule_key a template's `{{AS_OF:<rule_key>}}` token names -- one entry
# per nih.tools.asof filter (plus the aliased variants Q10/Q16 need for a
# joined/self-joined query), so a future correction to a visibility rule
# touches only asof.py.
_AS_OF_RULES: dict[str, Any] = {
    "cell_pm": asof.cell_pm_filter,
    "cell_pm_p": lambda as_of_local: asof.cell_pm_filter(as_of_local, table_alias="p."),
    "transport_pm": asof.transport_pm_filter,
    "transport_pm_p": lambda as_of_local: asof.transport_pm_filter(as_of_local, table_alias="p."),
    "alarms": lambda as_of_local: asof.alarms_filter(asof.as_of_to_utc(as_of_local)),
    "tickets": asof.tickets_filter,
    "changes": asof.changes_filter,
    "sw_history_h": lambda as_of_local: asof.sw_history_filter(as_of_local, table_alias="h."),
    "weather_observed": asof.weather_observed_filter,
    "care_contacts_event": lambda as_of_local: asof.event_time_filter(
        "contact_ts_local", as_of_local
    ),
    "dispatches_event": lambda as_of_local: asof.event_time_filter(
        "dispatched_ts_local", as_of_local
    ),
}

_AS_OF_TOKEN_RE = re.compile(r"\{\{AS_OF:(\w+)\}\}")
_IN_TOKEN_RE = re.compile(r"\{\{IN:(\w+):(\w+)\}\}")


def _mask_alarms(df: pd.DataFrame, as_of_local: datetime) -> pd.DataFrame:
    """`asof.mask_alarm_cleared_time` takes `as_of_utc`, not `as_of_local` -- convert once here."""
    return asof.mask_alarm_cleared_time(df, asof.as_of_to_utc(as_of_local))


def _mask_tickets(df: pd.DataFrame, as_of_local: datetime) -> pd.DataFrame:
    """Trim work notes first (needs the *unmasked* `closed_ts_local`), then mask future fields.

    Same order as `nih.tools.impact.get_tickets` -- see its module docstring
    for why the order matters.
    """
    trimmed = impact._trim_work_notes_column(df, as_of_local)
    return asof.mask_ticket_future_fields(trimmed, as_of_local)


# Post-fetch masking, dispatched by a template's `mask_rule` -- applied after
# the as_of row-visibility filter, same two-layer split as nih.tools.asof.
_MASK_RULES: dict[str, Any] = {
    "alarms": _mask_alarms,
    "tickets": _mask_tickets,
    "changes": asof.mask_change_future_fields,
    "dispatches": asof.mask_dispatch_future_fields,
}


class QueryParamSpec(BaseModel):
    """One typed, validated parameter a query template accepts."""

    name: str
    type: Literal["str", "int", "float", "datetime", "list_str"]
    required: bool = True
    default: Any | None = None
    allowed_values: list[str] | None = None
    pattern: str | None = None
    description: str = ""


class DerivedParamSpec(BaseModel):
    """A window-bound parameter computed from `as_of` in Python (never SQL INTERVAL/date())."""

    name: str
    kind: Literal["offset", "day_start", "day_end"]
    anchor: Literal["as_of", "as_of_utc"] = "as_of"
    unit: Literal["days", "hours", "minutes"] | None = None
    amount: float | None = None


class QueryTemplate(BaseModel):
    """One approved, version-controlled "Ask the Network" query (Q01-Q20)."""

    id: str
    question: str
    description: str
    source_tables: list[str]
    sql: str
    summary_template: str
    params: list[QueryParamSpec] = Field(default_factory=list)
    derived_params: list[DerivedParamSpec] = Field(default_factory=list)
    mask_rule: str | None = None


@lru_cache
def _load_templates() -> dict[str, QueryTemplate]:
    """Parse `queries/query_library.yaml` once per process.

    Returns:
        Logical query id -> its `QueryTemplate`.

    Raises:
        ValueError: If the YAML contains a duplicate `id`.
    """
    raw = yaml.safe_load(_YAML_PATH.read_text(encoding="utf-8"))
    templates = [QueryTemplate(**entry) for entry in raw["templates"]]
    by_id = {t.id: t for t in templates}
    if len(by_id) != len(templates):
        raise ValueError("duplicate query template id in query_library.yaml")
    return by_id


@lru_cache
def _args_model_for(query_id: str) -> type[BaseModel]:
    """Build (once, cached) the pydantic args model for one template's `params`.

    `extra="forbid"` is what makes an unknown param a validation error;
    pydantic's own type coercion is what makes an ill-typed param one too.
    This same model is `ToolSpec.args_model` for the template's registry entry.

    Args:
        query_id: The template's id, e.g. "Q01".

    Returns:
        A dynamically-built `BaseModel` subclass with one field per param.
    """
    template = _load_templates()[query_id]
    fields: dict[str, Any] = {}
    for p in template.params:
        py_type = _TYPE_MAP[p.type]
        if p.required:
            fields[p.name] = (py_type, Field(description=p.description))
        else:
            fields[p.name] = (py_type | None, Field(default=p.default, description=p.description))
    return create_model(f"{query_id}Args", __config__=ConfigDict(extra="forbid"), **fields)


def _validate_semantic_constraints(template: QueryTemplate, validated: Mapping[str, Any]) -> None:
    """Enforce `allowed_values`/`pattern` beyond what plain type coercion checks.

    Args:
        template: The template being validated against.
        validated: The pydantic-validated params (type-correct, no unknowns).

    Raises:
        ValueError: If any value fails its `allowed_values`/`pattern` constraint.
    """
    for p in template.params:
        value = validated.get(p.name)
        if value is None or (not p.allowed_values and not p.pattern):
            continue
        values_to_check = value if p.type == "list_str" else [value]
        for v in values_to_check:
            if p.allowed_values and v not in p.allowed_values:
                raise ValueError(
                    f"{template.id}: param {p.name!r} value {v!r} not in "
                    f"allowed values {p.allowed_values}"
                )
            if p.pattern and not re.fullmatch(p.pattern, v):
                raise ValueError(
                    f"{template.id}: param {p.name!r} value {v!r} does not "
                    f"match pattern {p.pattern!r}"
                )


def _compute_derived_params(
    template: QueryTemplate, as_of_local: datetime, as_of_utc: datetime
) -> dict[str, Any]:
    """Compute every `derived_params` entry's value in Python.

    Args:
        template: The template whose `derived_params` to compute.
        as_of_local: The replay clock (local).
        as_of_utc: The replay clock (UTC), for `anchor: as_of_utc` entries.

    Returns:
        Derived param name -> computed `datetime` value.
    """
    anchors = {"as_of": as_of_local, "as_of_utc": as_of_utc}
    out: dict[str, Any] = {}
    for d in template.derived_params:
        anchor_value = anchors[d.anchor]
        if d.kind == "offset":
            assert d.unit is not None and d.amount is not None
            out[d.name] = anchor_value + timedelta(**{d.unit: d.amount})
        elif d.kind == "day_start":
            out[d.name] = datetime(anchor_value.year, anchor_value.month, anchor_value.day)
        else:  # day_end
            start = datetime(anchor_value.year, anchor_value.month, anchor_value.day)
            out[d.name] = start + timedelta(days=1)
    return out


def _resolve_as_of_tokens(sql: str, as_of_local: datetime) -> tuple[str, dict[str, Any]]:
    """Replace every `{{AS_OF:<rule_key>}}` token with its resolved WHERE-fragment.

    Args:
        sql: The template's raw SQL text.
        as_of_local: The replay clock.

    Returns:
        `(sql_with_tokens_resolved, bind_params_from_those_filters)`.
    """
    params: dict[str, Any] = {}

    def _replace(match: re.Match[str]) -> str:
        rule_key = match.group(1)
        filt: AsOfFilter = _AS_OF_RULES[rule_key](as_of_local)
        params.update(filt.params)
        return filt.where_sql

    return _AS_OF_TOKEN_RE.sub(_replace, sql), params


def _resolve_in_tokens(sql: str, bound: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """Replace every `{{IN:<param>:<column>}}` token with a portable `IN (...)` fragment.

    Args:
        sql: The template's SQL text (after as_of-token resolution).
        bound: The in-progress bound-params dict; must contain each
            referenced `list_str` param's raw list value.

    Returns:
        `(sql_with_tokens_resolved, per_element_bind_params)`.
    """
    extra: dict[str, Any] = {}

    def _replace(match: re.Match[str]) -> str:
        param_name, column = match.group(1), match.group(2)
        where_sql, list_params = dialect.in_clause(column, bound[param_name], param_name)
        extra.update(list_params)
        return where_sql

    return _IN_TOKEN_RE.sub(_replace, sql), extra


def _resolve_table_names(sql: str, source_tables: Sequence[str], backend: DataBackend) -> str:
    """Replace every bare logical table name with its backend-qualified identifier.

    Longest names first so one name can never partially clobber another.
    """
    for name in sorted(source_tables, key=len, reverse=True):
        sql = re.sub(rf"\b{re.escape(name)}\b", backend.table(name), sql)
    return sql


def _render_summary(
    template: QueryTemplate, validated: Mapping[str, Any], row_count: int, as_of_local: datetime
) -> str:
    """Render `summary_template` against the validated params + row count.

    Falls back to a plain row-count sentence if the template references a
    placeholder that isn't available (defensive -- every shipped template is
    tested, but a future template typo shouldn't crash the tool).
    """
    namespace: dict[str, Any] = {**validated, "row_count": row_count, "as_of": as_of_local}
    try:
        return template.summary_template.format(**namespace)
    except (KeyError, IndexError):
        return f"{row_count} row(s) for {template.id}"


def list_query_templates() -> list[dict[str, Any]]:
    """List every approved template's id, question, description, and params.

    For the M5 tool router and the M9 "Ask the Network" UI -- never exposes
    the underlying SQL.

    Returns:
        One dict per template, sorted by id.
    """
    return [
        {
            "id": t.id,
            "question": t.question,
            "description": t.description,
            "params": [p.model_dump() for p in t.params],
        }
        for t in sorted(_load_templates().values(), key=lambda t: t.id)
    ]


def run_query_template(
    query_id: str,
    params: Mapping[str, Any],
    as_of: datetime,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Validate, bind, and run one approved query template.

    Step 1: look up the template; validate `params` against its pydantic
        args model (rejects unknown/ill-typed params) plus `allowed_values`/
        `pattern` constraints.
    Step 2: compute `derived_params` (window bounds) from `as_of` in Python.
    Step 3: resolve `{{AS_OF:...}}` tokens (as_of WHERE-fragments) and
        `{{IN:...}}` tokens (portable `IN (...)` fragments), then table-name
        tokens -- all fixed substitutions, never from `params`' values.
    Step 4: run the bound SQL through the backend (read-only guard applies
        automatically, same as every other tool).
    Step 5: apply the template's post-fetch `mask_rule`, if any.

    Args:
        query_id: The template id, e.g. "Q01".
        params: Raw caller-supplied parameter values.
        as_of: Replay clock; no data after this instant is read.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` (`query_id` set), or an empty
        result with a warning if no rows are visible.

    Raises:
        KeyError: If `query_id` isn't a known template.
        pydantic.ValidationError: If a param is unknown or ill-typed.
        ValueError: If a param fails an `allowed_values`/`pattern` check.
        QueryNotAllowedError: If the resolved SQL somehow fails the
            read-only guard (should never happen for a shipped template).
    """
    backend = backend or get_backend()
    templates = _load_templates()
    if query_id not in templates:
        raise KeyError(f"unknown query template {query_id!r}; valid ids are: {sorted(templates)}")
    template = templates[query_id]

    args_model = _args_model_for(query_id)
    validated = args_model(**params).model_dump()
    _validate_semantic_constraints(template, validated)

    as_of_utc = asof.as_of_to_utc(as_of)
    bound: dict[str, Any] = {**validated, **_compute_derived_params(template, as_of, as_of_utc)}

    sql, as_of_params = _resolve_as_of_tokens(template.sql, as_of)
    bound.update(as_of_params)
    sql, in_params = _resolve_in_tokens(sql, bound)
    for p in template.params:
        if p.type == "list_str":
            bound.pop(p.name, None)
    bound.update(in_params)
    sql = _resolve_table_names(sql, template.source_tables, backend)

    try:
        df = backend.query(sql, bound)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if template.mask_rule:
        df = _MASK_RULES[template.mask_rule](df, as_of)

    if df.empty:
        return empty_result_with_warning(f"no rows visible for {query_id} at {as_of}")

    evidence = make_evidence(
        evidence_id=f"{query_id}:{as_of.isoformat()}",
        tool_name="run_query_template",
        title=template.question,
        summary=_render_summary(template, validated, len(df), as_of),
        df=df,
        source_tables=template.source_tables,
        as_of=as_of,
        query_id=query_id,
    )
    return ToolResult(evidence=[evidence])
