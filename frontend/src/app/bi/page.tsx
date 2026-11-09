"use client";

/**
 * BI Dashboards page: embeds the Power BI secure-embed URL when configured.
 *
 * Data source: GET /api/powerbi/config (src/hooks/use-powerbi-config.ts).
 * Until M8 configures NIH_POWERBI_EMBED_URL, shows a friendly setup note.
 */

import { BarChart3 } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { usePowerBIConfig } from "@/hooks/use-powerbi-config";

export default function BiDashboardsPage() {
  const { data, isLoading } = usePowerBIConfig();

  if (isLoading) {
    return <div className="h-[70vh] animate-pulse rounded-lg bg-muted" />;
  }

  if (!data?.embed_url) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>BI Dashboards</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex flex-col items-center gap-3 py-16 text-center text-muted-foreground">
            <BarChart3 className="size-10" />
            <p className="max-w-md text-sm">
              No Power BI report is configured yet. Set{" "}
              <code className="rounded bg-muted px-1 py-0.5">NIH_POWERBI_EMBED_URL</code> in the
              backend environment to embed the live DirectQuery report here (M8).
            </p>
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className="h-[calc(100vh-7rem)]">
      <CardContent className="h-full p-0">
        <iframe
          title="Power BI report"
          src={data.embed_url}
          className="h-full w-full rounded-xl border-0"
          allowFullScreen
        />
      </CardContent>
    </Card>
  );
}
