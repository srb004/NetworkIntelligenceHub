"use client";

/**
 * Knowledge Base: search the knowledge vault, click a hit to view the full document.
 *
 * Data source: GET /api/kb/search + GET /api/kb/document/{doc_id}
 * (src/hooks/use-kb-search.ts, src/hooks/use-kb-document.ts).
 */

import { ArrowLeft, Search } from "lucide-react";
import { useState } from "react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useKbDocument } from "@/hooks/use-kb-document";
import { useKbSearch } from "@/hooks/use-kb-search";
import { useReplayClock } from "@/lib/replay-clock-provider";

interface SearchHitRow {
  doc_id: string;
  title: string;
  doc_type: string;
  owner: string;
  doc_date: string;
  section_path: string;
  snippet: string;
  score: number;
}

function DocumentViewer({ docId, onBack }: { docId: string; onBack: () => void }) {
  const { asOf } = useReplayClock();
  const { data, isLoading } = useKbDocument(docId, asOf);
  const chunks = (data?.evidence[0]?.rows ?? []) as {
    chunk_id: string;
    section_path: string;
    snippet: string;
  }[];

  return (
    <Card>
      <CardHeader className="flex-row items-center gap-2 space-y-0">
        <button
          type="button"
          onClick={onBack}
          className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted"
        >
          <ArrowLeft className="size-4" />
        </button>
        <CardTitle className="text-sm text-foreground">{docId}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {isLoading && <div className="h-24 animate-pulse rounded-lg bg-muted" />}
        {!isLoading && chunks.length === 0 && (
          <p className="text-sm text-muted-foreground">
            Document not visible at this replay moment.
          </p>
        )}
        {chunks.map((chunk, idx) => (
          <div key={idx} className="rounded-lg border border-border p-2">
            <p className="mb-1 text-xs font-semibold text-muted-foreground">
              {chunk.section_path}
            </p>
            <p className="text-sm whitespace-pre-wrap">{chunk.snippet}</p>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

export default function KnowledgeBasePage() {
  const { asOf } = useReplayClock();
  const [query, setQuery] = useState("");
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const { data, isLoading } = useKbSearch(query, asOf);
  const hits = (data?.evidence[0]?.rows ?? []) as unknown as SearchHitRow[];

  if (selectedDocId) {
    return (
      <div className="mx-auto max-w-3xl">
        <DocumentViewer docId={selectedDocId} onBack={() => setSelectedDocId(null)} />
      </div>
    );
  }

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4">
      <div className="relative">
        <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search release notes, runbooks, post-incident reports…"
          className="pl-8"
        />
      </div>

      {isLoading && <div className="h-32 animate-pulse rounded-lg bg-muted" />}

      {!isLoading && query.trim() && hits.length === 0 && (
        <p className="text-sm text-muted-foreground">
          {data?.warnings[0] ?? "No matches."}
        </p>
      )}

      <div className="flex flex-col gap-2">
        {hits.map((hit, idx) => (
          <Card
            key={idx}
            className="cursor-pointer transition-colors hover:bg-muted/50"
            onClick={() => setSelectedDocId(hit.doc_id)}
          >
            <CardContent className="flex flex-col gap-1 py-3">
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm font-semibold">
                  {hit.doc_id} — {hit.title}
                </p>
                <span className="text-xs text-muted-foreground">{hit.doc_date}</span>
              </div>
              <p className="text-xs text-muted-foreground">{hit.section_path}</p>
              <p className="text-sm">{hit.snippet}</p>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
