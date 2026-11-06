# powerbi/

Power BI Premium Per User (PPU) project: semantic model, report pages, DAX notes, and the
"embed for your organization" setup guide.

## What will live here

- PBIP project files (semantic model + report, DirectQuery against the Databricks `nih_gold`
  schema).
- DAX measure notes.
- Embed setup guide: Entra ID app registration, MSAL config, and how the frontend's
  `powerbi-client-react` component authenticates and loads reports.
- Replay streamer config so Power BI visuals respect the same demo `as_of` clock as the agents.

See `docs/02_architecture.md` for the embedding decision (PPU, "embed for your organization",
user owns data) and `docs/adr/0001-stack-choice.md` for the rationale.

## Filled in by

**M8** (Power BI: semantic model, report pages, embed in portal, replay streamer).
