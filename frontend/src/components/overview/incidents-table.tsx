"use client";

/** Candidate incidents table; "Investigate" opens Root Cause AI pre-filled. */

import { useRouter } from "next/navigation";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { CandidateIncident } from "@/lib/types";

function severityVariant(severity: CandidateIncident["severity"]) {
  return severity === "critical" ? "destructive" : "warning";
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
              <td className="py-2 pr-4 font-mono text-xs">{incident.incident_id}</td>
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
                  size="sm"
                  onClick={() => {
                    const params = new URLSearchParams({
                      incident_id: incident.incident_id,
                      question: `What is the root cause of ${incident.incident_id} and what should we do?`,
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
