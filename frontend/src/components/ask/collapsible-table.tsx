"use client";

/** One Ask the Network result table: collapses beyond 5 rows with a "show all" toggle. */

import { useState } from "react";

import type { AskTable } from "@/lib/types";

const PREVIEW_ROW_COUNT = 5;

export function CollapsibleTable({ table }: { table: AskTable }) {
  const [expanded, setExpanded] = useState(false);
  const rows = expanded ? table.rows : table.rows.slice(0, PREVIEW_ROW_COUNT);
  const hiddenCount = table.rows.length - PREVIEW_ROW_COUNT;

  return (
    <div className="flex flex-col gap-1">
      <p className="text-xs font-medium text-muted-foreground">{table.title}</p>
      <div className="overflow-x-auto rounded-md border border-border">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-border bg-muted/50">
              {table.columns.map((col) => (
                <th key={col} className="px-2 py-1 font-medium whitespace-nowrap">
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIdx) => (
              <tr key={rowIdx} className="border-b border-border/60 last:border-0">
                {table.columns.map((col) => (
                  <td key={col} className="px-2 py-1 whitespace-nowrap">
                    {String(row[col] ?? "—")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {hiddenCount > 0 && (
        <button
          type="button"
          className="self-start text-xs text-primary hover:underline"
          onClick={() => setExpanded((e) => !e)}
        >
          {expanded ? "Show fewer rows" : `Show all ${table.rows.length} rows`}
        </button>
      )}
    </div>
  );
}
