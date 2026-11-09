"use client";

/**
 * The portal's app shell: theme + replay-clock providers, sidebar, top bar.
 *
 * Where this sits in the flow: src/app/layout.tsx -> [this component] ->
 * every page (src/app/**\/page.tsx) as `children`.
 */

import type { ReactNode } from "react";

import { Sidebar } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";
import { ReplayClockProvider } from "@/lib/replay-clock-provider";
import { ThemeProvider } from "@/lib/theme-provider";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <ThemeProvider>
      <ReplayClockProvider>
        <div className="flex h-screen w-full overflow-hidden">
          <Sidebar />
          <div className="flex flex-1 flex-col overflow-hidden">
            <Topbar />
            <main className="flex-1 overflow-y-auto bg-muted/30 p-4 md:p-6">{children}</main>
          </div>
        </div>
      </ReplayClockProvider>
    </ThemeProvider>
  );
}
