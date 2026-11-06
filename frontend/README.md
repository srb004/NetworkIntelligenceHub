# frontend/

Next.js (App Router) + TypeScript (strict) + Tailwind + shadcn/ui portal for the Network
Intelligence Hub.

## What will live here

- Overview page, Root Cause AI page (agent trace + evidence + action arbitration), Ask the
  Network (text-to-SQL chat), Knowledge Base, and Replay/Settings controls.
- Embedded Power BI reports via `powerbi-client-react`, authenticated with MSAL (Entra ID).
- API types mirrored from the backend's pydantic schemas in `src/lib/types.ts`.

See `docs/02_architecture.md` for the component layout and `docs/04_demo_storyline.md` for the
intended UI flow and wording.

## Filled in by

**M1** (this milestone — placeholder home page only). The real portal shell and pages arrive in
**M7** (shell + Overview + Root Cause AI), **M8** (Power BI embed), and **M9** (Ask the Network
+ Knowledge Base, polish).

## Local development

```bash
cd frontend
npm run dev     # start the dev server
npm run lint    # eslint
npm run build   # production build / type-check
```
