/**
 * Splits LLM-written prose that embeds raw `evidence_id` strings inline
 * (e.g. "...(get_neighbors_with_headroom:MKC021:2026-10-30T21:15:00)...")
 * into text/citation segments, by literal matching against the known,
 * exact evidence_id set -- not a generic regex, since an evidence_id can
 * itself contain commas (e.g. a multi-site id), which would make a
 * comma-split heuristic misfire.
 */

export interface CitationSegment {
  kind: "text" | "citation";
  text: string;
  evidenceId?: string;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Split `text` on every known evidence_id in `ordinals`, longest ids matched first. */
export function splitTextWithCitations(
  text: string,
  ordinals: Map<string, number>,
): CitationSegment[] {
  const ids = [...ordinals.keys()].sort((a, b) => b.length - a.length);
  if (ids.length === 0) return [{ kind: "text", text }];

  const pattern = new RegExp(ids.map(escapeRegExp).join("|"), "g");
  const segments: CitationSegment[] = [];
  let lastIndex = 0;

  for (const match of text.matchAll(pattern)) {
    const start = match.index ?? 0;
    if (start > lastIndex) {
      segments.push({ kind: "text", text: text.slice(lastIndex, start) });
    }
    segments.push({ kind: "citation", text: match[0], evidenceId: match[0] });
    lastIndex = start + match[0].length;
  }
  if (lastIndex < text.length) {
    segments.push({ kind: "text", text: text.slice(lastIndex) });
  }
  return segments;
}

/**
 * Strip every known evidence_id substring (and one tightly-wrapping bracket/
 * quote/paren, if present) out of `text`, for layouts that render citation
 * chips separately rather than inline (e.g. a sub-card with chips aligned
 * right) -- the caller renders `bullet.evidence_ids` as its own chip row.
 */
export function stripCitationIds(text: string, ordinals: Map<string, number>): string {
  const ids = [...ordinals.keys()].sort((a, b) => b.length - a.length);
  if (ids.length === 0) return text;

  const pattern = new RegExp(`[(["']?(?:${ids.map(escapeRegExp).join("|")})[)\\]"']?`, "g");
  return text
    .replace(pattern, "")
    .replace(/\s{2,}/g, " ")
    .replace(/\s+([.,;:!?])/g, "$1")
    .trim();
}
