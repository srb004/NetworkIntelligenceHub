/** "Why this, why not others" discriminator checklist, per candidate L3 failure mode. */

import { Check, CircleHelp, X } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { DiscriminatorResult } from "@/lib/types";

const VERDICT_LABEL: Record<DiscriminatorResult["verdict"], string> = {
  supports: "Supports",
  contradicts: "Contradicts",
  unknown: "Inconclusive",
};

function CheckIcon({ passed }: { passed: boolean | null }) {
  if (passed === null) return <CircleHelp className="size-3.5 text-muted-foreground" />;
  return passed ? (
    <Check className="size-3.5 text-emerald-500" />
  ) : (
    <X className="size-3.5 text-red-500" />
  );
}

export function DiscriminatorScorecard({ results }: { results: DiscriminatorResult[] }) {
  if (results.length === 0) return null;

  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        Why this, why not others
      </p>
      {results.map((result) => (
        <Card key={result.l3_failure_mode}>
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <CardTitle className="text-sm text-foreground">{result.l3_failure_mode}</CardTitle>
            <span className="text-xs font-medium text-muted-foreground">
              {VERDICT_LABEL[result.verdict]}
            </span>
          </CardHeader>
          <CardContent>
            <ul className="flex flex-col gap-1">
              {result.checks.map((check) => (
                <li key={check.name} className="flex items-start gap-1.5 text-xs">
                  <CheckIcon passed={check.passed} />
                  <span>
                    <span className="font-medium">{check.name}:</span> {check.detail}
                  </span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
