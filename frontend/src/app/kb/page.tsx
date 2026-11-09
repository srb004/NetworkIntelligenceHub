"use client";

/**
 * Knowledge Base: search the knowledge vault, or browse all documents, then
 * open a hit in a side panel scrolled to the matching section.
 *
 * Data source: GET /api/kb/documents + GET /api/kb/search
 * (src/hooks/use-kb-documents.ts, src/hooks/use-kb-search.ts).
 */

import { Search } from "lucide-react";
import { useState } from "react";

import { KbDocumentPanel } from "@/components/kb/kb-document-panel";
import { KbResultCard } from "@/components/kb/kb-result-card";
import { KbSampleQuestionChips } from "@/components/kb/kb-sample-question-chips";
import { KbSearchStepsCard } from "@/components/kb/kb-search-steps-card";
import { Input } from "@/components/ui/input";
import { useKbDocuments } from "@/hooks/use-kb-documents";
import { useKbSearch } from "@/hooks/use-kb-search";
import { highlightMatches } from "@/lib/highlight-matches";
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

interface DocSummaryRow {
  doc_id: string;
  title: string;
  doc_type: string;
  owner: string;
  doc_date: string;
  section_count: number;
}

interface SelectedDoc {
  docId: string;
  matchedSection: string | null;
}

const RESULT_GRID_CLASS = "grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4";

export default function KnowledgeBasePage() {
  const { asOf } = useReplayClock();
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<SelectedDoc | null>(null);

  const { data: docsData } = useKbDocuments(asOf);
  const docs = (docsData?.evidence[0]?.rows ?? []) as unknown as DocSummaryRow[];
  const docCount = docsData?.evidence[0]?.row_count ?? docs.length;
  const sectionCount = docs.reduce((sum, doc) => sum + (doc.section_count ?? 0), 0);
  const docTypes = [...new Set(docs.map((doc) => doc.doc_type))].sort();

  const hasQuery = query.trim().length > 0;
  const { data: searchData, isLoading: isSearching } = useKbSearch(query, asOf);
  const hits = (searchData?.evidence[0]?.rows ?? []) as unknown as SearchHitRow[];

  return (
    <div className="flex w-full min-w-0 flex-col gap-4">
      <KbSearchStepsCard docCount={docCount} sectionCount={sectionCount} docTypes={docTypes} />

      <div className="relative">
        <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search release notes, runbooks, post-incident reports…"
          className="pl-8"
        />
      </div>

      <KbSampleQuestionChips onPick={setQuery} />

      {hasQuery ? (
        <>
          {isSearching && <div className="h-32 animate-pulse rounded-lg bg-muted" />}
          {!isSearching && hits.length === 0 && (
            <p className="text-sm text-muted-foreground">{searchData?.warnings[0] ?? "No matches."}</p>
          )}
          {!isSearching && hits.length > 0 && (
            <div className={RESULT_GRID_CLASS}>
              {hits.map((hit, idx) => (
                <KbResultCard
                  key={`${hit.doc_id}-${idx}`}
                  docType={hit.doc_type}
                  title={hit.title}
                  sectionLabel={hit.section_path}
                  snippet={highlightMatches(hit.snippet, query)}
                  date={hit.doc_date}
                  onClick={() => setSelected({ docId: hit.doc_id, matchedSection: hit.section_path })}
                />
              ))}
            </div>
          )}
        </>
      ) : (
        <div className={RESULT_GRID_CLASS}>
          {docs.map((doc) => (
            <KbResultCard
              key={doc.doc_id}
              docType={doc.doc_type}
              title={doc.title}
              sectionLabel={`${doc.section_count} section${doc.section_count === 1 ? "" : "s"}`}
              snippet={doc.owner}
              date={doc.doc_date}
              onClick={() => setSelected({ docId: doc.doc_id, matchedSection: null })}
            />
          ))}
        </div>
      )}

      {selected && (
        <KbDocumentPanel
          docId={selected.docId}
          matchedSection={selected.matchedSection}
          onClose={() => setSelected(null)}
        />
      )}
    </div>
  );
}
