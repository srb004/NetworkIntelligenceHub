# Claude Code prompt – Milestone M4: Knowledge vault search (RAG)

> Prerequisite: M3-B committed. The LLM is **Azure OpenAI** (verified with `scripts/check_openai_key.py`: chat
> deployment `gpt-5-mini` and embedding deployment `text-embedding-3-small` both PASS, api_version `2025-01-01-preview`).
> Settings live in the repo-root `.env` (Claude Code must never read it).
> Start Claude Code in `Desktop\Verizon_POC` in **plan mode** and paste everything below the line.

---

We are starting **Milestone M4 – Knowledge vault search (RAG)** of the Network Intelligence Hub.

**Read first:** `CLAUDE.md`, `docs/02_architecture.md`, `docs/03_milestones.md` (M4), `docs/tools_catalog.md`,
`backend/src/nih/tools/{evidence,asof,registry}.py`, `backend/src/nih/config/{settings,constants}.py`,
`qih_telecom_synthetic_v1/knowledge_vault/_doc_index.csv` and all 12 `KV-*.md` files, and the skills
`coding-standards` and `verizon-rca-project-context`. Show me a plan and **wait for approval**.

### Step 0 – Fix .env loading (bug found)
`Settings` uses `env_file=".env"`, which is resolved relative to the **current working directory**. Every `just`
recipe runs `cd backend && ...`, so the repo-root `.env` is never loaded (settings silently fall back to defaults,
and the API key is missing). Fix: resolve the repo-root `.env` absolutely from the settings module's location (keep
`backend/.env` as an optional second file if you like), and add a unit test that settings resolve the root `.env`
path regardless of CWD (use a temp file, never the real `.env`). Also include `scripts/check_openai_key.py` (already
added by Bharath, a diagnostic that never prints the key) in the next commit after a lint pass.

### Step 0b – Azure OpenAI support in settings + one LLM/embedding factory
- Add `azure_openai` to the `LLMProvider` enum and these documented settings: `azure_openai_endpoint`,
  `azure_openai_api_version` (default `2025-01-01-preview`), `azure_openai_chat_deployment`,
  `azure_openai_embedding_deployment`. They are already in `.env.example`; align names and comments.
- New module `backend/src/nih/llm/factory.py` with `get_chat_model()` (LangChain `AzureChatOpenAI` or `ChatOpenAI`,
  for M5) and `get_embedder()` (returns a small `Embedder` protocol: `embed(texts) -> list[list[float]]`, backed by
  `AzureOpenAIEmbeddings`/`OpenAIEmbeddings`). On Azure, the deployment names are what get passed. This is the
  **only** place provider differences live; everything else depends on the protocol. Unit-test it with fake settings
  (no network).

### Goal
Let the agents (M5) and the Knowledge tab (M9) find the right passage in 12 documents (release notes, upgrade and
rollback procedures, runbooks, post-incident reports) with a citation (doc_id + section), **respecting time**: a
document published after `as_of` must not be found.

Key demo passages the search must surface for the hero question at `as_of = 2026-10-30 19:15`:
- **KV-001** row **KI-7712**, buried in a long known-issues table: buffer exhaustion above ~65% utilisation on 7.5.0
  → apply SB-HIGHLOAD or roll back to 7.4.2.
- **KV-004** post-incident report (Market West stadium): the same pattern, steering made it worse, early 7.5.0 trial
  software.
- **KV-006** steering procedure and **KV-003** rollback procedure, when asked about those actions.

### Design (keep it simple and explainable; the corpus is small, about 1.5k words)
1. **Chunking – `backend/src/nih/rag/chunker.py`:** split each Markdown doc by headings (`#`, `##`, `###`), keeping the
   heading path (e.g. "Known issues > KI-7712"). **Markdown tables are split row by row, with the header row repeated
   in each chunk**, so one known-issue row becomes one retrievable chunk. Each chunk carries doc_id, title, doc_type,
   owner, doc_date (from `_doc_index.csv`), section_path, text and chunk_id.
2. **Index build – `scripts/build_kb_index.py` (+ `just build-kb`):** read the vault **read-only** from
   `qih_telecom_synthetic_v1/knowledge_vault/`. Embed chunks via `nih.llm.factory.get_embedder()` (Azure deployment
   `text-embedding-3-small`; batch, retry, timeout; key from settings and never logged). Write `data/kb/kb_chunks.parquet` (gitignored) **and** a Delta table
   `dbx_migration_poc.nih_reference.kb_chunks` (via the data layer's writer path or a small dedicated writer; this is
   the only write the backend does, so keep it in the script, not in tools). Cache embeddings by a content hash so
   rebuilds are cheap.
3. **Retrieval – `backend/src/nih/rag/retriever.py`:** **hybrid search** = BM25 keyword score (exact IDs like
   "KI-7712", "CSR-OS 7.5.0", "SB-HIGHLOAD" matter) + embedding cosine similarity, combined with reciprocal rank fusion.
   Pure Python / numpy over the parquet (no vector DB needed at this size; note in an ADR that Databricks Vector
   Search is the scale-up path). If no API key or no network → BM25-only, with a warning, so offline demo mode still
   works.
4. **as_of filter:** only chunks whose `doc_date ≤ as_of`. Document this rule in `tools/asof.py` or reuse it there.
5. **Tools – `backend/src/nih/tools/knowledge.py`:** `search_knowledge(query, as_of, k=5, doc_types=None)` and
   `get_document(doc_id, as_of)`, returning `Evidence` (title, section_path, snippet, score, doc_id, doc_date,
   doc_type). Register them in `registry.py` with LLM-facing descriptions (e.g. "search vendor release notes, procedures
   and past incident reports").

### Tests
- Unit (no network; deterministic fake embedder): chunker splits table rows with the header repeated; heading paths
  are correct; BM25 finds "KI-7712" exactly; RRF fusion order; as_of hides future docs; BM25-only fallback works.
- Retrieval quality (integration, real embeddings), a small labelled set in `backend/tests/data/kb_queries.yaml`:
  - "packet loss and queue drops under heavy load after router upgrade to 7.5.0" @ 30 Oct 19:15 → KV-001 KI-7712 chunk
    in the **top 3**, KV-004 in the **top 5**.
  - same query @ **2026-10-18** → KV-001 (published 19 Oct) **not returned** (time safety).
  - "preconditions for traffic steering to neighbour cells" → KV-006 top 1.
  - "how to roll back CSR software to previous build" → KV-003 top 1.
  - "cell carrying no traffic but no alarms" → KV-010 top 1.
  - "GNSS holdover expired" → KV-012 top 1.
  Report hit@1 / hit@3 / hit@5 in the checkpoint.

### Finish
Docs: `docs/02_architecture.md` (RAG section), `docs/tools_catalog.md`, `docs/adr/0002-rag-design.md`, and
`docs/03_milestones.md` (M4 ✅, M5 ⏳). `just lint` / `typecheck` / `test` / `test-integration` green. Propose the commit
`feat(backend): M4 knowledge vault hybrid search (RAG)` and wait. Do not push. Reply with the checkpoint format (include
the retrieval table and the top-3 results with snippets for the hero query) and **stop**.
