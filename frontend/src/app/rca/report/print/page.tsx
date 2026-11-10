"use client";

/**
 * Print-optimised RCA report: a standalone page (no app shell/sidebar) opened
 * by ReportPanel's "Export PDF" button in a new tab. The button stashes
 * {report, evidence} in localStorage first (this route takes no props, and
 * localStorage is shared by every tab on this origin),
 * then this page reads it back, renders an A4-styled layout (`@media print`
 * in globals.css), and triggers `window.print()` -- "Export PDF" is really
 * "choose Save as PDF in the browser's print dialog": no new backend
 * dependency, no client-side PDF library.
 *
 * Section order matches the markdown export: the 3 summary blocks, then
 * Evidence, Actions, Timeline, Appendix -- citations render as plain `[n]`
 * footnote markers (not clickable chips; nothing to click on paper), resolved
 * against the numbered Evidence list.
 */

import { useEffect, useState } from "react";

import { Logo } from "@/components/brand/logo-mark";
import { stripCitationIds } from "@/lib/citations";
import { buildEvidenceOrdinals } from "@/lib/evidence-ordinals";
import { PRINT_REPORT_STORAGE_KEY, type PrintReportPayload } from "@/lib/rca-print-storage";

function confidenceLabel(confidence: number): string {
  return `${Math.round(confidence * 100)}% confidence`;
}

export default function RcaReportPrintPage() {
  const [data, setData] = useState<PrintReportPayload | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    try {
      // Written by the report's "Export PDF" button (localStorage is shared across tabs).
      const raw = localStorage.getItem(PRINT_REPORT_STORAGE_KEY);
      // eslint-disable-next-line react-hooks/set-state-in-effect -- syncing from localStorage
      setData(raw ? (JSON.parse(raw) as PrintReportPayload) : null);
    } catch {
      setData(null);
    }
    setLoaded(true);
  }, []);

  useEffect(() => {
    if (!data) return;
    const id = setTimeout(() => window.print(), 350);
    return () => clearTimeout(id);
  }, [data]);

  if (!loaded) return null;

  if (!data) {
    return (
      <div className="p-10 text-sm text-muted-foreground">
        No report found to print — open this page from the report&apos;s &quot;Export PDF&quot;
        button.
      </div>
    );
  }

  const { report } = data;
  const ordinals = buildEvidenceOrdinals(report);
  const clean = (text: string) => stripCitationIds(text, ordinals);
  const footnotes = (ids: string[]) => {
    const unique = [...new Set(ids)].map((id) => ordinals.get(id)).filter((n): n is number => !!n);
    return unique.length > 0 ? ` [${unique.sort((a, b) => a - b).join(", ")}]` : "";
  };

  return (
    <div className="print-report mx-auto max-w-[210mm] bg-background px-12 py-10 text-[11px] leading-relaxed text-foreground">
      <button
        type="button"
        onClick={() => window.print()}
        className="no-print fixed top-4 right-4 rounded-md border border-border bg-card px-3 py-1.5 text-xs text-foreground shadow-[var(--shadow-card)]"
      >
        Print / Save as PDF
      </button>

      <header className="mb-8 flex items-start justify-between gap-4 border-b border-border pb-4">
        <div className="min-w-0">
          <Logo className="mb-4 text-primary" />
          <h1 className="text-lg font-semibold text-foreground">Root Cause Analysis Report</h1>
          <p className="mt-1 break-words text-muted-foreground">
            {report.root_cause.l1_domain} / {report.root_cause.l2_subdomain} —{" "}
            {report.root_cause.l3_failure_mode}
          </p>
        </div>
        <div className="shrink-0 text-right text-muted-foreground">
          <p>Replay time: {report.appendix.run_metadata.as_of}</p>
          <p>{confidenceLabel(report.root_cause.confidence)}</p>
          <p>Generated: {report.appendix.run_metadata.generated_at}</p>
        </div>
      </header>

      <section className="mb-6">
        <h2 className="mb-2 text-sm font-semibold text-foreground">Most likely root cause</h2>
        <p className="mb-2 break-words">
          {clean(report.summary.root_cause.headline)}
          {footnotes(report.summary.root_cause.evidence_bullets.flatMap((b) => b.evidence_ids))}
        </p>
        <ul className="ml-4 list-disc">
          {report.summary.root_cause.evidence_bullets.map((b, i) => (
            <li key={i} className="break-words">
              {clean(b.text)}
              {footnotes(b.evidence_ids)}
            </li>
          ))}
        </ul>
      </section>

      <section className="mb-6">
        <h2 className="mb-2 text-sm font-semibold text-foreground">How to resolve it now</h2>
        {report.summary.resolve_now.action_name ? (
          <>
            <p className="font-medium break-words">
              {report.summary.resolve_now.action_name} ({report.summary.resolve_now.action_id}) —
              approval: {report.summary.resolve_now.approver}
            </p>
            <p className="mt-1 break-words">{clean(report.summary.resolve_now.expected_outcome)}</p>
            {report.summary.resolve_now.verification && (
              <p className="mt-1 break-words">
                Verified by: {report.summary.resolve_now.verification}
              </p>
            )}
            {report.summary.resolve_now.alternative && (
              <p className="mt-1 break-words">Alternative: {report.summary.resolve_now.alternative}</p>
            )}
          </>
        ) : (
          <p className="break-words">
            {clean(report.summary.resolve_now.expected_outcome) ||
              "No eligible action identified; monitor only."}
          </p>
        )}
      </section>

      <section className="mb-6">
        <h2 className="mb-2 text-sm font-semibold text-foreground">How to handle it in the future</h2>
        <ol className="ml-4 list-decimal">
          {report.summary.future_prevention.bullets.map((b, i) => (
            <li key={i} className="break-words">
              {clean(b)}
            </li>
          ))}
        </ol>
      </section>

      <section className="mb-6 break-before-page">
        <h2 className="mb-2 text-sm font-semibold text-foreground">Evidence</h2>
        <ol className="ml-4 list-decimal">
          {report.evidence_table.map((row) => (
            <li key={row.evidence_id} className="mb-1 break-words">
              <strong>{row.title}</strong>
              {row.verdict ? ` — ${row.verdict}` : ""}: {row.summary}
            </li>
          ))}
        </ol>
      </section>

      <section className="mb-6">
        <h2 className="mb-2 text-sm font-semibold text-foreground">Actions</h2>
        {report.recommended_action ? (
          <>
            <p className="break-words">
              <strong>{report.recommended_action.action_name}</strong> (
              {report.recommended_action.action_id}) — approval:{" "}
              {report.recommended_action.approval_required}
            </p>
            <p className="mt-1 break-words">{report.recommended_action.rationale}</p>
          </>
        ) : (
          <p>No eligible action identified; monitor only.</p>
        )}
        {report.rejected_actions.length > 0 && (
          <>
            <h3 className="mt-3 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
              Rejected actions
            </h3>
            <ul className="ml-4 list-disc">
              {report.rejected_actions.map((a) => (
                <li key={a.action_id} className="break-words">
                  {a.action_name} ({a.action_id}): {a.reason}
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      <section className="mb-6">
        <h2 className="mb-2 text-sm font-semibold text-foreground">Timeline</h2>
        {report.propagation_timeline.length === 0 ? (
          <p className="text-muted-foreground">(none)</p>
        ) : (
          <ul className="ml-4 list-disc">
            {report.propagation_timeline.map((t, i) => (
              <li key={i} className="break-words">
                {t.ts_local}: {clean(t.description)}
                {footnotes(t.evidence_ids)}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="break-before-page">
        <h2 className="mb-3 text-sm font-semibold text-foreground">Appendix</h2>

        <h3 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Ruled-out alternatives
        </h3>
        {report.red_herrings.length === 0 ? (
          <p className="mb-3 text-muted-foreground">(none)</p>
        ) : (
          <ul className="mb-3 ml-4 list-disc">
            {report.red_herrings.map((h, i) => (
              <li key={i} className="break-words">
                <strong>{h.l3_failure_mode}</strong>: {clean(h.dismissed_reason ?? h.narrative)}
              </li>
            ))}
          </ul>
        )}

        <h3 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Inconclusive hypotheses
        </h3>
        {report.appendix.inconclusive.length === 0 ? (
          <p className="mb-3 text-muted-foreground">(none)</p>
        ) : (
          <ul className="mb-3 ml-4 list-disc">
            {report.appendix.inconclusive.map((h, i) => (
              <li key={i} className="break-words">
                <strong>{h.l3_failure_mode}</strong> (confidence {h.confidence.toFixed(2)}):{" "}
                {clean(h.narrative)}
              </li>
            ))}
          </ul>
        )}

        <h3 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Discriminator scorecard
        </h3>
        <ul className="mb-3 ml-4 list-disc">
          {report.appendix.discriminator_scorecard.map((d) => (
            <li key={d.l3_failure_mode} className="break-words">
              <strong>{d.l3_failure_mode}</strong>: {d.verdict}
            </li>
          ))}
        </ul>

        <h3 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Other evidence
        </h3>
        <p className="mb-3 break-words text-muted-foreground">
          {report.appendix.other_evidence_ids.length === 0
            ? "(none)"
            : footnotes(report.appendix.other_evidence_ids).trim().replace(/^\[|\]$/g, "")}
        </p>

        <h3 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Run metadata
        </h3>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 text-muted-foreground">
          <dt>as_of</dt>
          <dd>{report.appendix.run_metadata.as_of}</dd>
          <dt>incident_id</dt>
          <dd>{report.appendix.run_metadata.incident_id ?? "(none)"}</dd>
          <dt>ranker_agreement_ratio</dt>
          <dd>{report.appendix.run_metadata.ranker_agreement_ratio ?? "(n/a)"}</dd>
          <dt>generated_at</dt>
          <dd>{report.appendix.run_metadata.generated_at}</dd>
        </dl>
      </section>
    </div>
  );
}
