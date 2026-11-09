import { Fragment, type ReactNode } from "react";

/**
 * A deliberately tiny markdown-ish renderer for Ask the Network's short
 * (2-5 sentence) LLM answers: `**bold**`, `- `/`* ` bullet lines, blank-line
 * paragraph breaks, single `\n` -> line break. No links, headers, tables, or
 * code fences -- unsupported syntax renders as literal text rather than
 * breaking. Deliberately not a full markdown library (no dependency added):
 * see docs/03_milestones.md's ASK2 notes for why.
 */

/** Render `**bold**` spans within one line of plain text. */
function renderInlineBold(text: string, keyPrefix: string): ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={`${keyPrefix}-${i}`}>{part.slice(2, -2)}</strong>;
    }
    return <Fragment key={`${keyPrefix}-${i}`}>{part}</Fragment>;
  });
}

function isBulletLine(line: string): boolean {
  return line.startsWith("- ") || line.startsWith("* ");
}

/** Render one blank-line-separated block as a paragraph or a bullet list. */
function renderBlock(block: string, blockIdx: number): ReactNode {
  const lines = block.split("\n").filter((l) => l.length > 0);
  if (lines.length > 0 && lines.every(isBulletLine)) {
    return (
      <ul key={blockIdx} className="list-disc pl-4">
        {lines.map((line, i) => (
          <li key={i}>{renderInlineBold(line.slice(2), `${blockIdx}-${i}`)}</li>
        ))}
      </ul>
    );
  }
  return (
    <p key={blockIdx}>
      {lines.map((line, i) => (
        <Fragment key={i}>
          {i > 0 && <br />}
          {renderInlineBold(line, `${blockIdx}-${i}`)}
        </Fragment>
      ))}
    </p>
  );
}

/** Render a short LLM answer as paragraphs/bullets/bold text -- see module docstring. */
export function renderMinimalMarkdown(text: string): ReactNode {
  const blocks = text.split(/\n{2,}/).filter((b) => b.trim().length > 0);
  return <div className="flex flex-col gap-2">{blocks.map(renderBlock)}</div>;
}
