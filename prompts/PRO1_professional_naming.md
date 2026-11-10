# Claude Code prompt – PRO1: professional naming pass (no "hero" or informal wording)

> Fresh session, `/model sonnet`, no plan mode. Paste everything below the line.

---

Professional-naming pass before a client demo (budget mode: concise, one short report). The product is shown to Verizon today, so
every user-visible word must read like an enterprise product. Context: `CLAUDE.md`, the whole repo **except** `qih_telecom_synthetic_v1/`
(read-only, never edit).

## 1. Find
Search case-insensitively across `backend/`, `frontend/`, `databricks/`, `scripts/`, `tests/`, `docs/`, `justfile`, `README.md`:
`hero`, `wow`, `magic`, `cheat`, `cheating`, `trick`, `smoking gun`, `gotcha`, `hack`, `oops`, `lol`, `cool`, `awesome`, `super`,
`killer`, `epic`, `demo hero`, `red herring` (user-facing only), `look-alike` (user-facing only), `INC-1016` / `INC-10xx` / `RS-0x`
(user-facing only), `CAND-` ids shown in the UI. Print a short table: file · line · current text · proposed text, grouped as
(a) user-visible (UI copy, report text, PDF/markdown export, API messages, saved demo-run names, prompts that shape report wording) and
(b) internal (identifiers, test names, comments, internal docs).

## 2. Replace, with this vocabulary
| Informal | Professional |
|---|---|
| hero incident / hero case / hero run | primary scenario · "Concert night, Riverside East" · `primary_scenario` in identifiers |
| hero (in test/file names) | `primary_scenario` (e.g. `test_hero_rca_integration.py` → `test_primary_scenario_rca_integration.py`) |
| red herring (user-facing) | ruled-out alternative |
| look-alike (user-facing) | similar-symptom case |
| smoking gun | decisive evidence |
| wow moment / magic | key outcome |
| cheating / no cheating | data leakage / time-safe (as_of) analysis |
| INC/RS/CAND ids in UI | plain descriptions (ring, sites, time window) |
Rules:
- **(a) user-visible: change all of them.** Saved demo runs keep the names `concert-night`, `steering-decision` and `early-warning`, with
  friendly labels "Concert night, Riverside East", "Steering decision" and "Early warning". Make sure no saved-run file, dropdown label or PDF
  contains "hero".
- **(b) internal:** rename identifiers, test names, comments and internal docs too, as long as it is mechanical and safe (git mv for files,
  update imports and references). Keep data-model column names and anything in `qih_telecom_synthetic_v1/` unchanged.
- The anti-leakage scan test must keep passing (no answer-key literals in agent code or prompts).
- Agent prompt files: keep their meaning; only replace informal words.
- `docs/04_demo_storyline.md`, `docs/demo_runbook.md`, `docs/architecture_walkthrough.md`, `README.md`: professional tone throughout.

## 3. Verify
`just lint`, `just typecheck`, `just test`, `npm run lint`, `npm run build`. Then search again for `hero` (case-insensitive) outside
`qih_telecom_synthetic_v1/` and `.git/` and show the remaining hits (target: none, or only explained exceptions). Restart nothing yourself.
Commit `chore: professional naming pass` (no push) without asking. Reply in ≤ 6 lines: counts of user-visible and internal changes,
renamed files, and any remaining exceptions. Stop.
