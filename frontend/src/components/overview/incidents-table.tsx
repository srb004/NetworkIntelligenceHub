"use client";

/** Candidate incidents table; "Investigate" opens Root Cause AI pre-filled. */

import { useRouter } from "next/navigation";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { CandidateIncident } from "@/lib/types";

function severityVariant(severity: CandidateIncident["severity"]) {
  return severity === "critical" ? "destructive" : "warning";
}

// Raw anomaly signal names (nih.tools.detect.Anomaly.signal) -> plain-English
// symptom phrases, so the auto-built investigate question reads naturally.
const SYMPTOM_LABEL: Record<string, string> = {
  sess_drop_rate_pct: "session drops",
  ho_sr_pct: "handover failures",
  rrc_setup_sr_pct: "RRC setup failures",
  cell_avail_pct: "cell availability drops",
  high_prb: "high PRB utilization",
  thp_degradation_pct: "throughput degradation",
  sleeping_cell_volume_ratio: "sleeping cells",
  ul_noise_rise_db: "uplink noise rise",
  traffic_drop_with_alarm: "traffic drop",
  loss_pct: "transport loss",
  out_queue_drops: "queue drops",
  in_crc_errors: "CRC errors",
  link_down: "link down",
};

function symptomLabel(signal: string): string {
  return SYMPTOM_LABEL[signal] ?? signal.replaceAll("_", " ");
}

/** First–last of a sorted site id range, e.g. ["MKC021","MKC022","MKC028"] -> "MKC021–MKC028". */
function siteRangeLabel(siteIds: string[]): string {
  if (siteIds.length === 0) return "the affected sites";
  const sorted = [...siteIds].sort();
  return sorted.length === 1 ? sorted[0] : `${sorted[0]}–${sorted[sorted.length - 1]}`;
}

/**
 * Human, demo-facing incident label -- never the internal `incident_id`
 * (e.g. "CAND-R3-..."), per the product rule of hiding candidate-incident ids
 * from the UI. e.g. "Riverside East · 8 sites · since 18:30".
 */
function humanIncidentLabel(incident: CandidateIncident): string {
  const scopeLabel =
    incident.scope === "market"
      ? `Rings ${incident.rings.join(", ")}`
      : `Ring ${incident.ring_id ?? "unknown"}`;
  const siteCount = incident.site_ids.length;
  const since = incident.start_local.slice(11, 16);
  return `${scopeLabel} · ${siteCount} site${siteCount === 1 ? "" : "s"} · since ${since}`;
}

/**
 * Build a natural-language investigate question from a candidate incident,
 * instead of pre-filling the internal `incident_id` (e.g. "CAND-R3-...")
 * into the question box.
 */
function buildInvestigateQuestion(incident: CandidateIncident): string {
  const scopeLabel =
    incident.scope === "market"
      ? `rings ${incident.rings.join(", ")}`
      : `ring ${incident.ring_id ?? "unknown"}`;
  const symptoms = incident.top_symptoms.map(symptomLabel).join(" and ") || "anomalies";
  const sinceTime = incident.start_local.slice(11, 16);
  return (
    `Sites ${siteRangeLabel(incident.site_ids)} on ${scopeLabel} show ${symptoms} ` +
    `since ${sinceTime}. What is the root cause and what should we do?`
  );
}

export function IncidentsTable({ incidents }: { incidents: CandidateIncident[] }) {
  const router = useRouter();

  if (incidents.length === 0) {
    return <p className="text-sm text-muted-foreground">No open incidents at this moment.</p>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border text-xs text-muted-foreground uppercase">
            <th className="py-2 pr-4 font-medium">Incident</th>
            <th className="py-2 pr-4 font-medium">Scope</th>
            <th className="py-2 pr-4 font-medium">Severity</th>
            <th className="py-2 pr-4 font-medium">Sites</th>
            <th className="py-2 pr-4 font-medium">Top symptoms</th>
            <th className="py-2" />
          </tr>
        </thead>
        <tbody>
          {incidents.map((incident) => (
            <tr key={incident.incident_id} className="border-b border-border/60 last:border-0">
              <td className="py-2 pr-4 text-xs">{humanIncidentLabel(incident)}</td>
              <td className="py-2 pr-4">{incident.ring_id ?? incident.rings.join(", ")}</td>
              <td className="py-2 pr-4">
                <Badge variant={severityVariant(incident.severity)}>{incident.severity}</Badge>
              </td>
              <td className="py-2 pr-4">{incident.site_ids.length}</td>
              <td className="py-2 pr-4 text-xs text-muted-foreground">
                {incident.top_symptoms.join(", ")}
              </td>
              <td className="py-2 text-right">
                <Button
                  variant="default"
                  size="sm"
                  onClick={() => {
                    const params = new URLSearchParams({
                      incident_id: incident.incident_id,
                      question: buildInvestigateQuestion(incident),
                      incident_label: humanIncidentLabel(incident),
                    });
                    router.push(`/rca?${params.toString()}`);
                  }}
                >
                  Investigate
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
