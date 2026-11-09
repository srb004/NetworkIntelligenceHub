import { Fragment, type ReactNode } from "react";

/**
 * Highlights the query's words inside a knowledge-vault search snippet.
 *
 * Deliberately tiny (no dependency added): splits on whitespace, drops
 * 2-letter-or-shorter words (stopword-ish noise: "a", "to", "in"), then
 * wraps every case-insensitive match in a single pass so overlapping words
 * never double-highlight the same character.
 */

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function highlightMatches(text: string, query: string): ReactNode {
  const terms = [...new Set(query.split(/\s+/).map((t) => t.trim()).filter((t) => t.length > 2))];
  if (terms.length === 0) return text;

  const pattern = new RegExp(`(${terms.map(escapeRegExp).join("|")})`, "gi");
  const parts = text.split(pattern);
  const lowerTerms = new Set(terms.map((t) => t.toLowerCase()));

  return parts.map((part, i) =>
    lowerTerms.has(part.toLowerCase()) ? (
      <mark key={i} className="rounded-sm bg-primary/25 text-foreground">
        {part}
      </mark>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    ),
  );
}
