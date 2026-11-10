"use client";

/**
 * Recommended-action card: approval-required details, Approve/Reject buttons
 * (local-state toast only -- no backend write, per the M6/M7 task scope).
 */

import { CheckCircle2, ShieldAlert, XCircle } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { RecommendedAction, RejectedAction } from "@/lib/types";

interface ActionCardProps {
  recommended: RecommendedAction | null;
  rejected: RejectedAction[];
}

export function ActionCard({ recommended, rejected }: ActionCardProps) {
  const [decision, setDecision] = useState<"approved" | "rejected" | null>(null);

  return (
    <div className="flex flex-col gap-3">
      {recommended ? (
        <Card className="border-l-4 border-l-primary">
          <CardHeader className="flex-row items-start justify-between gap-2 space-y-0">
            <CardTitle className="min-w-0 break-words text-sm text-foreground">
              Recommended: {recommended.action_name}
            </CardTitle>
            <Badge variant="outline" className="shrink-0">
              risk tier {recommended.risk_tier}
            </Badge>
          </CardHeader>
          <CardContent className="flex flex-col gap-2 text-sm">
            <p>{recommended.rationale}</p>
            <p className="flex items-center gap-1 text-xs text-muted-foreground">
              <ShieldAlert className="size-3.5" />
              Approval required: {recommended.approval_required} · Blast radius limit:{" "}
              {recommended.blast_radius_limit}
            </p>
            {decision === null ? (
              <div className="mt-1 flex gap-2">
                <Button size="sm" onClick={() => setDecision("approved")}>
                  Approve
                </Button>
                <Button size="sm" variant="outline" onClick={() => setDecision("rejected")}>
                  Reject
                </Button>
              </div>
            ) : (
              <div
                className={`mt-1 flex items-center gap-1.5 rounded-md px-2 py-1 text-xs ${
                  decision === "approved" ? "bg-healthy/10 text-healthy" : "bg-destructive/10 text-destructive"
                }`}
              >
                {decision === "approved" ? (
                  <CheckCircle2 className="size-3.5" />
                ) : (
                  <XCircle className="size-3.5" />
                )}
                {decision === "approved"
                  ? `${recommended.action_id} approved (local demo state only).`
                  : `${recommended.action_id} rejected (local demo state only).`}
              </div>
            )}
          </CardContent>
        </Card>
      ) : (
        <p className="text-sm text-muted-foreground">No action recommended for this run.</p>
      )}

      {rejected.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            Rejected alternatives
          </p>
          {rejected.map((action) => (
            <div
              key={action.action_id}
              className="rounded-lg border border-destructive/30 bg-destructive/5 p-2 text-xs text-destructive"
            >
              <p className="font-semibold">{action.action_name}</p>
              <p>{action.reason}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
