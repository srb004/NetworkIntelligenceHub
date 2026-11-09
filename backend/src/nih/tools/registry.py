"""The tool registry: every evidence tool, described for an LLM to call.

Where this sits in the flow:
    nih.tools.{network,transport,alarms,changes,topology,context,impact} ->
    [this module] -> nih.agents (M5 binds these to LangGraph/LangChain tool
    calling, without rewriting any tool).

What it does:
    Collects one `ToolSpec` per public tool function: its name, an
    LLM-facing description of what it answers and when to call it, and the
    pydantic input schema M5 validates arguments against.

Key domain notes:
    - Every tool here is read-only and `as_of`-safe (see `nih.tools.asof`);
      the registry adds no new behaviour, it only describes what already
      exists so M5 doesn't need to hand-write tool-calling glue.
    - Descriptions are written for the LLM that will read them when
      deciding which tool to call -- they state what evidence the tool
      returns and the scenario it is useful for, not just its signature.
    - `ToolSpec.handler` is typed `Callable[..., Any]`, not
      `Callable[..., ToolResult]` (M3-A's original typing): M3-B's
      `detect_anomalies`/`group_incidents` are batch/analytical functions
      returning typed lists (`list[Anomaly]`, `(list[CandidateIncident],
      list[dict])`), not a single cited `Evidence` lookup -- forcing them
      into `ToolResult` would mean inventing an artificial wrapper with no
      real benefit. `run_query_template` (the 20 Qxx entries) still returns
      `ToolResult`, as does every M3-A tool and `check_action`/`rank_actions`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from pydantic import BaseModel

from nih.tools import (
    actions,
    alarms,
    changes,
    context,
    detect,
    impact,
    knowledge,
    network,
    topology,
    transport,
)
from nih.tools import query_library as qlib


@dataclass(frozen=True)
class ToolSpec:
    """One callable evidence tool, described for LLM tool-calling."""

    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[..., Any]


TOOL_REGISTRY: list[ToolSpec] = [
    ToolSpec(
        name="get_site_kpis",
        description=(
            "RAN KPIs (RRC setup success, session drop rate, handover success, "
            "throughput, PRB utilisation) for one or more sites, counter-aggregated "
            "across every cell at each site. Use for 'how is this site/cluster "
            "performing' questions."
        ),
        args_model=network.GetSiteKpisArgs,
        handler=network.get_site_kpis,
    ),
    ToolSpec(
        name="get_cell_kpis",
        description=(
            "RAN KPIs at individual-cell grain, for specific cells or every cell at "
            "given sites. Use when a site-level view is too coarse, e.g. to find "
            "which single cell is driving a site's drop rate."
        ),
        args_model=network.GetCellKpisArgs,
        handler=network.get_cell_kpis,
    ),
    ToolSpec(
        name="get_kpi_baseline",
        description=(
            "Compares current site KPIs to a same-hour-prior-week or "
            "prior-event baseline. Use to tell whether tonight's numbers are "
            "abnormal, e.g. comparing a concert night to the same sites' "
            "behaviour at the last comparable event."
        ),
        args_model=network.GetKpiBaselineArgs,
        handler=network.get_kpi_baseline,
    ),
    ToolSpec(
        name="get_csr_transport",
        description=(
            "Max/p95 utilisation and packet loss per transport CSR/link over a "
            "window. Use to check a specific router's backhaul health."
        ),
        args_model=transport.GetCsrTransportArgs,
        handler=transport.get_csr_transport,
    ),
    ToolSpec(
        name="compare_rings",
        description=(
            "Builds a control-group comparison: packet loss on two transport "
            "rings at comparable utilisation. Same load, different loss points "
            "to a router/software cause rather than capacity -- use this "
            "whenever a capacity explanation is being tested against a peer ring."
        ),
        args_model=transport.CompareRingsArgs,
        handler=transport.compare_rings,
    ),
    ToolSpec(
        name="utilisation_history",
        description=(
            "Raw utilisation/loss time series for CSRs over an arbitrary "
            "(possibly historical) window. Use to answer 'did these routers "
            "carry this much load before, and with what loss?' -- e.g. "
            "comparing tonight to a prior event on the same routers."
        ),
        args_model=transport.UtilisationHistoryArgs,
        handler=transport.utilisation_history,
    ),
    ToolSpec(
        name="get_active_alarms",
        description=(
            "Alarms currently active (raised, not yet cleared) on a site or "
            "ring. Use to see current faults without the noise of already-"
            "cleared history."
        ),
        args_model=alarms.GetActiveAlarmsArgs,
        handler=alarms.get_active_alarms,
    ),
    ToolSpec(
        name="get_core_alarms",
        description=(
            "Alarms currently active on core-domain network elements "
            "(AMF/MME pools etc.) -- these have no site/ring, unlike every "
            "other alarm. Use once detect_anomalies/group_incidents flags a "
            "market-wide candidate incident, to find the core-domain root "
            "cause behind it."
        ),
        args_model=alarms.GetCoreAlarmsArgs,
        handler=alarms.get_core_alarms,
    ),
    ToolSpec(
        name="alarm_storm_summary",
        description=(
            "Alarm counts grouped by type/severity/maintenance-flag over a "
            "window. Use to tell a real fault (few, high-severity, "
            "non-maintenance alarms) apart from noise (many low-severity or "
            "maintenance-flagged alarms)."
        ),
        args_model=alarms.AlarmStormSummaryArgs,
        handler=alarms.alarm_storm_summary,
    ),
    ToolSpec(
        name="get_sw_footprint",
        description=(
            "Every CSR currently running a given software build. Use to "
            "establish blast radius once a build is suspected, e.g. 'which "
            "other routers run this build?'."
        ),
        args_model=changes.GetSwFootprintArgs,
        handler=changes.get_sw_footprint,
    ),
    ToolSpec(
        name="get_sw_state",
        description=(
            "The software build active on specific CSR nodes at a point in "
            "time. Use to confirm a rollout or a rollback actually took effect "
            "by the time being asked about."
        ),
        args_model=changes.GetSwStateArgs,
        handler=changes.get_sw_state,
    ),
    ToolSpec(
        name="get_recent_changes",
        description=(
            "Changes (software rollouts, config, steering) started or planned "
            "on given sites/rings within a lookback window. Use to answer "
            "'what changed before this started?'."
        ),
        args_model=changes.GetRecentChangesArgs,
        handler=changes.get_recent_changes,
    ),
    ToolSpec(
        name="get_ring_members",
        description=(
            "Every site on a transport ring, with each site's CSR's current "
            "software build. Use to enumerate a ring's membership and shared "
            "software footprint."
        ),
        args_model=topology.GetRingMembersArgs,
        handler=topology.get_ring_members,
    ),
    ToolSpec(
        name="get_site_context",
        description=(
            "A site's ring, CSR (with current build), uplink topology, "
            "circuit provider, weather zone, and power backup. Use for "
            "general site orientation at the start of an investigation."
        ),
        args_model=topology.GetSiteContextArgs,
        handler=topology.get_site_context,
    ),
    ToolSpec(
        name="get_neighbors_with_headroom",
        description=(
            "Checks whether a cell's (or a site's cells') RAN neighbours have "
            "steering headroom: neighbour PRB utilisation, the neighbour's "
            "serving CSR's backhaul utilisation, and any open transport alarm "
            "on that CSR. Use before recommending traffic steering (ACT-STEER-01) "
            "-- this directly evaluates its preconditions."
        ),
        args_model=topology.GetNeighborsWithHeadroomArgs,
        handler=topology.get_neighbors_with_headroom,
    ),
    ToolSpec(
        name="get_events",
        description=(
            "Venue-proximate events (concerts, games) overlapping a time "
            "window; the event calendar is always visible, scheduled or past. "
            "Use to check for an expected-load explanation."
        ),
        args_model=context.GetEventsArgs,
        handler=context.get_events,
    ),
    ToolSpec(
        name="get_weather_alerts",
        description=(
            "Observed weather alerts (storms, high wind) in a zone or a "
            "site's zone over a window. Use to test or dismiss a weather "
            "explanation."
        ),
        args_model=context.GetWeatherAlertsArgs,
        handler=context.get_weather_alerts,
    ),
    ToolSpec(
        name="get_power_status",
        description=(
            "A site's power backup type plus any currently-active power "
            "alarm (mains failure, on battery/generator). Use to test or "
            "dismiss a power explanation."
        ),
        args_model=context.GetPowerStatusArgs,
        handler=context.get_power_status,
    ),
    ToolSpec(
        name="get_tickets",
        description=(
            "Trouble tickets visible at this point in time, with any future "
            "resolution masked and work notes trimmed to what was known then. "
            "Use for customer-impact evidence and to check what the NOC had "
            "actually written down by this time -- never trust "
            "`category_reported` as ground truth."
        ),
        args_model=impact.GetTicketsArgs,
        handler=impact.get_tickets,
    ),
    ToolSpec(
        name="get_care_contacts",
        description=(
            "Customer-care contact counts by category over a window. Use as "
            "a customer-impact signal independent of NOC tickets."
        ),
        args_model=impact.GetCareContactsArgs,
        handler=impact.get_care_contacts,
    ),
    ToolSpec(
        name="get_dispatches",
        description=(
            "Field dispatch records for a site or ticket, with future "
            "arrival/completion masked. Use to see what field work is "
            "already in progress."
        ),
        args_model=impact.GetDispatchesArgs,
        handler=impact.get_dispatches,
    ),
    ToolSpec(
        name="list_incident_history",
        description=(
            "Lists NOC trouble tickets created in a [start, end] window, "
            "grouped by parent/duplicate into incidents (first seen, title, "
            "severity P1 critical..P4 low, sites, status as of the replay "
            "clock). Use for 'what incidents happened in the last N days' "
            "questions -- detect_anomalies only looks at one instant, this "
            "looks across a window. The window is clipped to the replay "
            "clock: nothing created after as_of is ever returned."
        ),
        args_model=impact.ListIncidentHistoryArgs,
        handler=impact.list_incident_history,
    ),
    ToolSpec(
        name="check_action",
        description=(
            "Deterministically assesses whether a specific catalogued action "
            "(e.g. ACT-STEER-01, ACT-CSR-RB-01) is eligible against specific "
            "targets right now -- named precondition checks, not an opinion. "
            "Use before recommending or rejecting any action; this is the "
            "demo's core safety check (e.g. it is what rejects traffic "
            "steering onto an already-defective ring)."
        ),
        args_model=actions.CheckActionArgs,
        handler=actions.check_action,
    ),
    ToolSpec(
        name="rank_actions",
        description=(
            "Lists and assesses every plausible candidate action for a "
            "taxonomy L3 root-cause failure mode (e.g. 'Software defect - "
            "QoS/queuing'), ordered by risk tier. Use once a root cause is "
            "established, to see which responses are even eligible -- final "
            "selection by severity is still the caller's judgment call."
        ),
        args_model=actions.RankActionsArgs,
        handler=actions.rank_actions,
    ),
    ToolSpec(
        name="detect_anomalies",
        description=(
            "Scans every site/cell/CSR for KPI readings outside their "
            "healthy range (absolute thresholds plus a same-hour-of-day "
            "7-day baseline), as of a point in time. Use to find where "
            "something might be wrong before you know what to investigate."
        ),
        args_model=detect.DetectAnomaliesArgs,
        handler=detect.detect_anomalies,
    ),
    ToolSpec(
        name="group_incidents",
        description=(
            "Clusters a list of anomalies (from detect_anomalies) by ring "
            "into candidate incidents, separating out 'high PRB alone, "
            "nothing else wrong' as merely informational rather than a real "
            "incident. Use right after detect_anomalies to turn raw signals "
            "into something worth investigating."
        ),
        args_model=detect.GroupIncidentsArgs,
        handler=detect.group_incidents,
    ),
    ToolSpec(
        name="search_knowledge",
        description=(
            "Searches vendor release notes, upgrade/rollback procedures, "
            "runbooks and past post-incident reports for passages relevant "
            "to a free-text question, with a citation (doc_id + section). "
            "Use to find documented known issues, workarounds, or precedent "
            "for the symptoms under investigation -- a document published "
            "after as_of is never returned."
        ),
        args_model=knowledge.SearchKnowledgeArgs,
        handler=knowledge.search_knowledge,
    ),
    ToolSpec(
        name="get_document",
        description=(
            "Returns every visible section of one specific knowledge-vault "
            "document by id (e.g. 'KV-001'). Use once search_knowledge has "
            "pointed at a document and the full procedure/report is needed, "
            "not just the matching passage."
        ),
        args_model=knowledge.GetDocumentArgs,
        handler=knowledge.get_document,
    ),
    ToolSpec(
        name="list_documents",
        description=(
            "Lists every knowledge-vault document visible at this point in "
            "time (id, title, type, owner, publication date, section "
            "count), with no query text needed. Use to browse or count what "
            "the knowledge base holds, rather than to answer a specific "
            "question -- for that, use search_knowledge instead."
        ),
        args_model=knowledge.ListDocumentsArgs,
        handler=knowledge.list_documents,
    ),
]

# One ToolSpec per approved "Ask the Network" query template (Q01-Q20),
# generated directly from query_library.yaml so this list can never drift
# from the templates themselves.
QUERY_TEMPLATE_TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name=template["id"],
        description=f"{template['question']} {template['description']}".strip(),
        args_model=qlib._args_model_for(template["id"]),
        handler=partial(qlib.run_query_template, template["id"]),
    )
    for template in qlib.list_query_templates()
]

TOOL_REGISTRY = TOOL_REGISTRY + QUERY_TEMPLATE_TOOL_SPECS

_TOOLS_BY_NAME = {spec.name: spec for spec in TOOL_REGISTRY}


def list_tools() -> list[ToolSpec]:
    """Return every registered `ToolSpec`."""
    return list(TOOL_REGISTRY)


def get_tool(name: str) -> ToolSpec:
    """Look up a single `ToolSpec` by name.

    Args:
        name: Tool name, e.g. "get_sw_footprint".

    Returns:
        The matching `ToolSpec`.

    Raises:
        KeyError: If `name` isn't a registered tool.
    """
    try:
        return _TOOLS_BY_NAME[name]
    except KeyError as exc:
        valid = ", ".join(sorted(_TOOLS_BY_NAME))
        raise KeyError(f"unknown tool {name!r}; valid tools are: {valid}") from exc
