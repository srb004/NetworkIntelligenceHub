/**
 * Shared API types, mirrored field-for-field from the backend's pydantic
 * response models (backend/src/nih/{tools,agents,api}/**).
 *
 * Where this sits in the flow:
 *   backend JSON responses -> [these types] -> src/hooks/* -> page components.
 *
 * Keep in sync by hand: a backend model rename/field change should be
 * reflected here in the same change, not inferred at runtime.
 */

// --- Shared primitives (nih.tools.evidence) ---

export interface TimeWindow {
  start: string;
  end: string;
}

export type Verdict = "supports" | "contradicts" | "neutral";

export interface Evidence {
  evidence_id: string;
  tool_name: string;
  title: string;
  summary: string;
  verdict: Verdict | null;
  rows: Record<string, unknown>[];
  row_count: number;
  columns: string[];
  source_tables: string[];
  query_id: string | null;
  time_window: TimeWindow | null;
  as_of: string;
  generated_at: string;
  notes: string[];
}

export interface ToolResult {
  evidence: Evidence[];
  warnings: string[];
}

// --- GET /api/clock ---

export interface DemoMoment {
  key: string;
  label: string;
  as_of: string;
  description: string;
  question: string | null;
}

export interface ClockResponse {
  default_as_of: string;
  demo_moments: DemoMoment[];
}

// --- GET /api/overview ---

export type HealthStatus = "healthy" | "degraded" | "critical";

export interface KpiSummary {
  as_of: string;
  latest_interval: string | null;
  open_incidents: number;
  degraded_sites: number;
  total_sites: number;
  active_alarms: number;
  root_cause_groups: number;
  avg_drop_pct: number | null;
  avg_loss_pct: number | null;
}

export interface TrendPoint {
  ts_local: string;
  avg_drop_pct: number | null;
  avg_loss_pct: number | null;
}

/** Per-KPI 6h sparkline (oldest first, 7 points) + same-hour-yesterday baseline. */
export interface KpiHistory {
  open_incidents_sparkline: number[];
  degraded_sites_sparkline: number[];
  active_alarms_sparkline: number[];
  avg_drop_pct_sparkline: (number | null)[];
  avg_loss_pct_sparkline: (number | null)[];
  yesterday_open_incidents: number;
  yesterday_degraded_sites: number;
  yesterday_active_alarms: number;
  yesterday_avg_drop_pct: number | null;
  yesterday_avg_loss_pct: number | null;
}

export interface SitePoint {
  site_id: string;
  ring_id: string | null;
  latitude: number | null;
  longitude: number | null;
  health: HealthStatus;
  drop_pct: number | null;
  loss_pct: number | null;
  alarm_count_total: number;
}

export interface OverviewResponse {
  kpis: KpiSummary;
  history: KpiHistory;
  trend: TrendPoint[];
  sites: SitePoint[];
}

// --- GET /api/incidents (nih.tools.detect) ---

export type AnomalySeverity = "info" | "warning" | "critical";

export interface Anomaly {
  entity_type: "site" | "cell" | "csr";
  entity_id: string;
  ring_id: string | null;
  signal: string;
  observed_value: number;
  baseline_value: number | null;
  threshold: number;
  severity: AnomalySeverity;
  evidence_id: string;
}

export interface CandidateIncident {
  incident_id: string;
  start_local: string;
  ring_id: string | null;
  site_ids: string[];
  top_symptoms: string[];
  severity: "warning" | "critical";
  anomalies: Anomaly[];
  scope: "ring" | "market";
  rings: string[];
  core_evidence: Evidence[];
}

export interface InformationalEntry {
  ring_id: string;
  site_ids: string[];
  note: string;
}

export interface IncidentsResponse {
  incidents: CandidateIncident[];
  informational: InformationalEntry[];
}

// --- Root Cause AI (nih.agents.state + POST /api/rca/*) ---

export type TraceEventKind =
  | "started"
  | "tool_call"
  | "tool_result"
  | "finding"
  | "decision"
  | "completed"
  | "error";

export interface TraceEvent {
  ts: string;
  node: string;
  kind: TraceEventKind;
  message: string;
  evidence_ids: string[];
  /** Set only on a "tool_result" event: one deterministic "what this tool call showed" line. */
  conclusion: string | null;
}

export interface Hypothesis {
  hypothesis_id: string;
  l1_domain: string;
  l2_subdomain: string;
  l3_failure_mode: string;
  root_cause_object: string;
  confidence: number;
  supporting_evidence_ids: string[];
  contradicting_evidence_ids: string[];
  narrative: string;
  dismissed: boolean;
  dismissed_reason: string | null;
}

export interface TimelineEntry {
  ts_local: string;
  description: string;
  evidence_ids: string[];
}

export interface EvidenceRow {
  evidence_id: string;
  title: string;
  summary: string;
  verdict: Verdict | null;
  tool_name: string;
  /** This report's stable [E#] display number -- assigned once, cited evidence first. */
  ordinal: number;
  /** "cited" = shown in the Evidence tab; "other" = Appendix's "Other Evidence" section only. */
  importance: "cited" | "other";
}

export interface RecommendedAction {
  action_id: string;
  action_name: string;
  rationale: string;
  approval_required: string;
  risk_tier: number;
  blast_radius_limit: string;
  /** The action catalog's verification text -- how success is checked. */
  verification: string;
  /** The action catalog's rollback/alternative text -- the one-line fallback. */
  rollback: string;
}

export interface RejectedAction {
  action_id: string;
  action_name: string;
  reason: string;
}

export interface PreconditionCheck {
  name: string;
  rule_text: string;
  observed_value: unknown;
  threshold: unknown;
  passed: boolean;
  evidence_id: string | null;
}

export interface ActionAssessment {
  action_id: string;
  action_name: string;
  eligible: boolean;
  checks: PreconditionCheck[];
  failed_checks: PreconditionCheck[];
  warnings: string[];
  info: string[];
  risk_tier: number;
  approval_required: string;
  blast_radius_limit: string;
  verification: string;
  rollback: string;
  procedure_doc_id: string | null;
}

export type DiscriminatorVerdict = "supports" | "contradicts" | "unknown";

export interface DiscriminatorCheck {
  name: string;
  passed: boolean | null;
  detail: string;
  evidence_ids: string[];
}

export interface DiscriminatorResult {
  l3_failure_mode: string;
  checks: DiscriminatorCheck[];
  verdict: DiscriminatorVerdict;
}

// --- Story-first summary (RCAReport.summary) ---

export interface SummaryEvidenceBullet {
  text: string;
  evidence_ids: string[];
}

export interface RootCauseBlock {
  headline: string;
  confidence: number;
  evidence_bullets: SummaryEvidenceBullet[];
}

export interface ResolveNowBlock {
  action_id: string | null;
  action_name: string | null;
  approver: string | null;
  expected_outcome: string;
  verification: string;
  alternative: string;
}

export interface FuturePreventionBlock {
  bullets: string[];
}

export interface StructuredSummary {
  root_cause: RootCauseBlock;
  resolve_now: ResolveNowBlock;
  future_prevention: FuturePreventionBlock;
}

// --- Appendix (RCAReport.appendix) ---

export interface RunMetadata {
  as_of: string;
  incident_id: string | null;
  ranker_agreement_ratio: number | null;
  generated_at: string;
}

export interface ReportAppendix {
  /** Same content as `RCAReport.red_herrings` -- reachable from both places, not a rename. */
  ruled_out: Hypothesis[];
  /** Non-winner hypotheses that were surfaced but not explicitly dismissed. */
  inconclusive: Hypothesis[];
  discriminator_scorecard: DiscriminatorResult[];
  other_evidence_ids: string[];
  run_metadata: RunMetadata;
}

export interface RCAReport {
  incident_id: string | null;
  summary: StructuredSummary;
  root_cause: Hypothesis;
  propagation_timeline: TimelineEntry[];
  evidence_table: EvidenceRow[];
  red_herrings: Hypothesis[];
  appendix: ReportAppendix;
  recommended_action: RecommendedAction | null;
  rejected_actions: RejectedAction[];
  customer_impact_summary: string;
  markdown: string;
  generated_at: string;
  discriminator_scorecard: DiscriminatorResult[];
  ranker_agreement_ratio: number | null;
  proposed_action_review: ActionAssessment | null;
}

export interface RCASaveResponse {
  name: string;
  path: string;
}

/** `GET /api/rca/cached`: every saved run's name, for the "play a saved run" dropdown. */
export interface RCACachedRunsResponse {
  names: string[];
}

/** The `event: report` SSE payload: the report plus its full evidence store. */
export interface RcaReportPayload {
  report: RCAReport | null;
  evidence: Record<string, Evidence>;
}

// --- POST /api/ask/stream (nih.agents.ask_agent) ---

export interface AskTable {
  evidence_id: string;
  title: string;
  tool_name: string;
  columns: string[];
  rows: Record<string, unknown>[];
}

/** The `event: answer` SSE payload: the ask agent's final structured answer. */
export interface AskAgentAnswer {
  question: string;
  answer: string;
  tables: AskTable[];
  tools_used: string[];
  follow_up_questions: string[];
  suggest_rca: boolean;
  rca_suggestion_reason: string | null;
  warnings: string[];
}

/** One prior turn, resent to `POST /api/ask/stream` for conversation memory. */
export interface AskChatTurn {
  question: string;
  answer: string;
}

// --- GET /api/powerbi/config ---

export interface PowerBIConfigResponse {
  embed_url: string | null;
}

// --- GET /health ---

export interface HealthResponse {
  app_name: string;
  app_env: string;
  data_backend: string;
  version: string;
  llm_reachable: boolean;
}
