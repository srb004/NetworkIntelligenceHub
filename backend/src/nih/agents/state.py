"""Shared state and data contracts for the RCA LangGraph.

Where this sits in the flow:
    nih.agents.graph (StateGraph schema) -> every node in nih.agents.nodes
    (reads/writes `InvestigationState`) -> nih.api (M6, serializes the final
    state / streamed `TraceEvent`s for the UI).

What it does:
    Defines `InvestigationState` -- the one object threaded through the whole
    graph -- plus every pydantic model it's built from: the supervisor's
    dispatch decision, a specialist's `Finding`, a ranked `Hypothesis`, the
    streamed `TraceEvent`, and the final `RCAReport`.

Key domain notes:
    - Only fields written concurrently by parallel (`Send`-fanned) specialist
      nodes carry a reducer (`evidence`, `findings`, `trace`, `errors`); every
      other field is written by exactly one sequential node and needs none
      (LangGraph's default `LastValue` channel is correct for those).
    - `evidence` is keyed by `evidence_id` so later nodes (hypothesis_ranker,
      report_writer) can validate a claim's citations with an O(1) lookup
      against `nih.agents.validators`.
"""

from __future__ import annotations

import operator
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from nih.agents.discriminators import DiscriminatorResult
from nih.tools.actions import ActionAssessment
from nih.tools.evidence import Evidence, Verdict

# The seven specialist node names the supervisor may dispatch to -- matches
# docs/02_architecture.md's "Agent design" section and taxonomy.csv's
# distinct `routed_to_agent` values (excluding "triage", which short-circuits
# before any specialist is dispatched).
SPECIALIST_AGENT_NAMES: tuple[str, ...] = (
    "ran_agent",
    "transport_agent",
    "change_agent",
    "power_weather_agent",
    "event_context_agent",
    "core_agent",
    "knowledge_agent",
)


class IncidentRef(BaseModel):
    """The candidate incident an investigation is scoped to, if any."""

    incident_id: str | None = None
    ring_id: str | None = None
    site_ids: list[str] = Field(default_factory=list)
    scope: Literal["ring", "market"] = "ring"
    top_symptoms: list[str] = Field(default_factory=list)
    severity: Literal["warning", "critical"] | None = None


class RequestContext(BaseModel):
    """The investigation's immutable inputs."""

    question: str
    as_of: datetime
    incident: IncidentRef | None = None


class DispatchDecision(BaseModel):
    """The supervisor's structured-output taxonomy classification + routing call.

    `agents_to_dispatch` is the LLM's *proposal*; `supervisor.py` always
    corrects it against the taxonomy table and the "always include
    knowledge_agent + event_context_agent for a real incident" rule before
    it becomes `InvestigationState.assignments` -- this field is never used
    un-validated.
    """

    l1_domain: str | None = None
    l2_subdomain: str | None = None
    l3_failure_mode_guess: str | None = None
    agents_to_dispatch: list[str] = Field(default_factory=list)
    reasoning: str
    proposed_action_id: str | None = Field(
        default=None,
        description=(
            "If the question proposes a specific catalogued action (e.g. 'should we do "
            "X?'), the action_id it refers to -- extracted from the question text against "
            "the action catalog shown in the prompt. None if no specific action is proposed."
        ),
    )


class Finding(BaseModel):
    """One cited claim a specialist agent makes, extracted from its tool-calling turn."""

    finding_id: str
    agent_name: str
    claim: str
    evidence_ids: list[str] = Field(default_factory=list)
    direction: Verdict
    subject: str
    confidence: float = Field(ge=0.0, le=1.0)


class Hypothesis(BaseModel):
    """One ranked root-cause candidate, including dismissed alternatives (red herrings)."""

    hypothesis_id: str
    l1_domain: str
    l2_subdomain: str
    l3_failure_mode: str
    root_cause_object: str
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    narrative: str
    dismissed: bool = False
    dismissed_reason: str | None = None


class TraceEvent(BaseModel):
    """One streamed event describing graph/node/tool progress, for the live UI trace."""

    ts: datetime
    node: str
    kind: Literal[
        "started", "tool_call", "tool_result", "finding", "decision", "completed", "error"
    ]
    message: str
    evidence_ids: list[str] = Field(default_factory=list)
    conclusion: str | None = Field(
        default=None,
        description=(
            "Set only on a `tool_result` event: a deterministic one-line "
            "'what this tool call showed', built from the resulting "
            "Evidence.summary -- no extra LLM call. Powers the live trace's "
            "and the report's Timeline tab's 'Agent -> tool -> conclusion' line."
        ),
    )


class AgentError(BaseModel):
    """A degraded (non-fatal) failure recorded against one node."""

    node: str
    message: str
    ts: datetime


class UsageRecord(BaseModel):
    """One LLM call's token usage, for cost visibility (M5-B)."""

    node: str
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int


class TimelineEntry(BaseModel):
    """One step in the report's propagation/timeline narrative."""

    ts_local: datetime
    description: str
    evidence_ids: list[str] = Field(default_factory=list)


class EvidenceRow(BaseModel):
    """One row of the report's evidence table -- a thin projection of `Evidence`."""

    evidence_id: str
    title: str
    summary: str
    verdict: Verdict | None
    tool_name: str
    ordinal: int = Field(
        default=0,
        description=(
            "This report's stable [E#]/[#] display number -- assigned once over "
            "the whole evidence table (cited rows first), never renumbered per tab."
        ),
    )
    importance: Literal["cited", "other"] = Field(
        default="other",
        description=(
            "'cited' = cited by the top hypothesis or an action check (shown in the "
            "Evidence tab); 'other' = everything else (appendix only)."
        ),
    )


class RecommendedAction(BaseModel):
    """The action_arbiter's single recommendation, built from a deterministic `ActionAssessment`."""

    action_id: str
    action_name: str
    rationale: str
    approval_required: str
    risk_tier: int
    blast_radius_limit: str
    verification: str = Field(
        default="", description="The action catalog's verification text -- how success is checked."
    )
    rollback: str = Field(
        default="",
        description="The action catalog's rollback/alternative text -- the one-line fallback.",
    )


class RejectedAction(BaseModel):
    """One action the arbiter considered and rejected, with a code-derived reason."""

    action_id: str
    action_name: str
    reason: str


class SummaryEvidenceBullet(BaseModel):
    """One short, numbered-evidence bullet inside the root-cause summary block."""

    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class RootCauseBlock(BaseModel):
    """Summary block 1: "Most likely root cause" -- one sentence, confidence, 3 bullets."""

    headline: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_bullets: list[SummaryEvidenceBullet] = Field(default_factory=list)


class ResolveNowBlock(BaseModel):
    """Summary block 2: "How to resolve it now" -- the recommended action, plainly stated."""

    action_id: str | None = None
    action_name: str | None = None
    approver: str | None = None
    expected_outcome: str = ""
    verification: str = ""
    alternative: str = ""


class FuturePreventionBlock(BaseModel):
    """Summary block 3: "How to handle it in the future" -- 3-4 general prevention bullets."""

    bullets: list[str] = Field(default_factory=list)


class StructuredSummary(BaseModel):
    """The report's story-first summary: exactly the 3 blocks managers asked for."""

    root_cause: RootCauseBlock
    resolve_now: ResolveNowBlock
    future_prevention: FuturePreventionBlock


class RunMetadata(BaseModel):
    """Raw run metadata, shown only in the report's Appendix (never the summary)."""

    as_of: datetime
    incident_id: str | None
    ranker_agreement_ratio: float | None
    generated_at: datetime


class ReportAppendix(BaseModel):
    """Everything inconclusive, rejected, or merely supporting -- never shown outside the Appendix.

    `ruled_out` mirrors `RCAReport.red_herrings` (kept as a top-level field too,
    unchanged, since `tests/eval/run_eval.py` and
    `backend/tests/test_primary_scenario_rca_integration.py` already read
    `report.red_herrings` directly -- this is the same list, reachable from
    both places, not a rename).
    """

    ruled_out: list[Hypothesis] = Field(default_factory=list)
    inconclusive: list[Hypothesis] = Field(default_factory=list)
    discriminator_scorecard: list[DiscriminatorResult] = Field(default_factory=list)
    other_evidence_ids: list[str] = Field(default_factory=list)
    run_metadata: RunMetadata


class RCAReport(BaseModel):
    """The final deliverable: a cited, structured root-cause-analysis report."""

    incident_id: str | None
    summary: StructuredSummary
    root_cause: Hypothesis
    propagation_timeline: list[TimelineEntry] = Field(default_factory=list)
    evidence_table: list[EvidenceRow] = Field(default_factory=list)
    red_herrings: list[Hypothesis] = Field(default_factory=list)
    appendix: ReportAppendix
    recommended_action: RecommendedAction | None = None
    rejected_actions: list[RejectedAction] = Field(default_factory=list)
    customer_impact_summary: str
    markdown: str
    generated_at: datetime

    # --- M5-B ---
    discriminator_scorecard: list[DiscriminatorResult] = Field(default_factory=list)
    ranker_agreement_ratio: float | None = Field(
        default=None,
        description="Share of ranker self-consistency votes agreeing on the winning L3.",
    )
    proposed_action_review: ActionAssessment | None = Field(
        default=None,
        description=(
            "Set only when the question proposed a specific action (e.g. 'should we do "
            "X?') -- that action's own deterministic eligibility, independent of whichever "
            "action ends up recommended."
        ),
    )


def merge_evidence(a: dict[str, Evidence], b: dict[str, Evidence]) -> dict[str, Evidence]:
    """Reducer: union two evidence dicts, keyed by `evidence_id`.

    Used as the `InvestigationState.evidence` channel's reducer so evidence
    gathered by parallel (`Send`-fanned) specialists merges instead of one
    branch clobbering another's.
    """
    return {**a, **b}


class InvestigationState(BaseModel):
    """The one object threaded through every node of the RCA `StateGraph`.

    Fields written by exactly one sequential node (`triage`, `assignments`,
    `hypotheses`, `action_assessments`, `report`) use LangGraph's default
    last-write-wins channel. Fields written concurrently by parallel
    specialists (`evidence`, `findings`, `trace`, `errors`) carry an explicit
    reducer so every branch's contribution survives the fan-in.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    request: RequestContext
    triage: DispatchDecision | None = None
    assignments: list[str] = Field(default_factory=list)
    current_agent: str | None = None

    evidence: Annotated[dict[str, Evidence], merge_evidence] = Field(default_factory=dict)
    findings: Annotated[list[Finding], operator.add] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    discriminator_scorecard: list[DiscriminatorResult] = Field(default_factory=list)
    ranker_agreement_ratio: float | None = None
    action_assessments: list[ActionAssessment] = Field(default_factory=list)
    recommended_action_id: str | None = None
    action_rationale: str | None = None
    proposed_action_review: ActionAssessment | None = None
    report: RCAReport | None = None

    trace: Annotated[list[TraceEvent], operator.add] = Field(default_factory=list)
    errors: Annotated[list[AgentError], operator.add] = Field(default_factory=list)
    usage: Annotated[list[UsageRecord], operator.add] = Field(default_factory=list)
