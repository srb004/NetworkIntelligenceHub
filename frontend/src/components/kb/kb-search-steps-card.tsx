/** The Knowledge Base page's "how search works" header: 3 steps + corpus counts. */

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const STEPS = [
  "Documents are split into sections",
  "Keyword and meaning-based (hybrid) search finds the best matches",
  "Only documents published before the replay clock are shown",
];

interface KbSearchStepsCardProps {
  docCount: number;
  sectionCount: number;
  docTypes: string[];
}

export function KbSearchStepsCard({ docCount, sectionCount, docTypes }: KbSearchStepsCardProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-semibold text-foreground">
          How knowledge search works
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <ol className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          {STEPS.map((step, i) => (
            <li key={step} className="flex items-start gap-2 text-xs text-muted-foreground">
              <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-primary/10 text-[11px] font-semibold text-primary">
                {i + 1}
              </span>
              {step}
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap gap-1.5">
          <Badge variant="secondary">{docCount} documents</Badge>
          <Badge variant="secondary">{sectionCount} sections</Badge>
          {docTypes.map((type) => (
            <Badge key={type} variant="outline">
              {type}
            </Badge>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
