/**
 * Home page placeholder.
 *
 * Where this sits in the flow: this is the portal's entry route. It will become
 * the Overview page (incident summary, KPI tiles, links to Root Cause AI /
 * Ask the Network / Knowledge Base) in M7 — see docs/02_architecture.md and
 * docs/04_demo_storyline.md for the intended layout and content.
 *
 * For now it only confirms the app shell renders with the correct product name.
 */
export default function Home() {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-2 px-6 text-center">
      <h1 className="text-3xl font-semibold tracking-tight">
        Network Intelligence Hub
      </h1>
      <p className="max-w-md text-zinc-600 dark:text-zinc-400">
        Portal shell placeholder. The Overview and Root Cause AI pages arrive in
        milestone M7.
      </p>
    </main>
  );
}
