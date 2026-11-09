# ADR 0002: Knowledge vault RAG design

- **Status:** Accepted
- **Date:** 2026-11-09
- **Milestone:** M4 — Knowledge vault search (RAG)

## Context

Agents (M5) and the Knowledge tab (M9) need to find the right passage in the 12-document knowledge
vault (`qih_telecom_synthetic_v1/knowledge_vault/`: release notes, upgrade/rollback procedures,
runbooks, post-incident reports) with a citation (doc_id + section), while respecting `as_of` replay
safety — a document published after `as_of` must never be found. The corpus is small (~1.5k words, 12
documents), so the design goal is "simple and explainable" per the M4 task brief, not maximum scale.
See `docs/02_architecture.md`'s "Knowledge vault RAG (M4)" section for the implementation this ADR
underpins.

## Decision

**Chunking, not whole-document embedding:** `nih.rag.chunker.chunk_markdown_doc` splits each document
by heading (`#`/`##`/`###`), and splits a Markdown table row-by-row (header repeated in each chunk) —
so a single buried table row (KV-001's KI-7712 known-issue row) is independently retrievable rather
than diluted inside a whole-document or whole-table embedding.

**What gets embedded/scored is not the bare chunk body:** `nih.rag.chunker.chunk_search_text`
(document title + section path + body) is what is actually embedded and BM25-scored. Confirmed against
the real index during development: BM25 over bare body text ranked KV-006 below three unrelated
documents for the query "preconditions for traffic steering to neighbour cells", because KV-006's
Preconditions section body (a bullet list of thresholds) never literally contains the word
"preconditions" — only its own heading does. Prepending title + section path fixed this without any
further retuning, and is cheap (no extra embedding calls — the three fields already exist on every
chunk).

**Hybrid search, pure Python/numpy, no vector database:** `nih.rag.retriever.retrieve` combines a
hand-rolled BM25 (Okapi; `BM25_K1`/`BM25_B` are literature defaults, not corpus-tuned) with embedding
cosine similarity, fused by reciprocal rank fusion (`RRF_K`, the standard default). BM25 alone catches
exact-id queries ("KI-7712", "CSR-OS 7.5.0", "SB-HIGHLOAD") that an embedding can blur; embeddings
alone catch paraphrase/semantic queries BM25 misses entirely. Both run in memory over a DataFrame
loaded from a single parquet file — no vector index, no additional service, appropriate at dozens of
chunks. **Scale-up path:** Databricks Vector Search, pointed at the `nih_reference.kb_chunks` Delta
table this milestone already writes (see below) — a drop-in replacement for `embedding_scores` behind
the same `retrieve()` signature, the moment the corpus or query volume outgrows an in-memory scan.

**BM25-only fallback is a first-class mode, not an error path:** if no embedder is configured, the
index was built without one (no API key / no network), or a live query-time embedding call fails,
`retrieve` degrades to BM25-only and reports why in `warnings` — the offline demo must still answer
knowledge questions.

**`as_of` visibility is date-granularity, not SQL:** `nih.tools.asof.kb_doc_visible(doc_date,
as_of_local)` is `doc_date <= as_of_local.date()`. `_doc_index.csv`'s `doc_date` carries no
time-of-day, so there is nothing finer to compare against; this is a plain Python predicate (Layer 3
in `asof.py`, alongside the SQL-fragment and pandas-masking layers) rather than a SQL `WHERE` fragment,
since the vault is never queried through `nih.data` at all.

**The Delta write is script-local, not a new `nih.data` write path:** `scripts/build_kb_index.py`
writes `data/kb/kb_chunks.parquet` and, separately, the Delta table `nih_reference.kb_chunks` (staged
through the existing `nih_reference.kb_docs` Unity Catalog volume, then one `CREATE OR REPLACE TABLE
... AS SELECT * FROM read_files(...)`). This intentionally bypasses `nih.data.base.assert_read_only`
(DDL is never permitted through `DataBackend.query`) via its own short-lived
`databricks-sql-connector` connection — the one write the backend makes, confined entirely to this
build script. Nothing in `nih.tools`/`nih.rag.retriever` reads this Delta table back; retrieval reads
the local parquet directly, so the Delta table exists purely for parity/persistence and as the future
Vector Search source table, not as a runtime dependency.

## Consequences

- Rebuilding the index (`just build-kb`) after an edit to the vault is cheap: `content_hash` (sha256
  of `chunk_search_text`, not the bare body) lets unchanged chunks reuse their previous embedding
  rather than re-calling the embeddings API.
- `BM25_K1`/`BM25_B`/`RRF_K` are named constants in `nih.config.constants`, not tuned against this
  corpus — if retrieval quality regresses as the vault grows, these are the first parameters to
  revisit, alongside whether `chunk_search_text`'s simple concatenation remains sufficient.
- Moving to Databricks Vector Search later means replacing `embedding_scores`'s in-memory cosine scan
  with a Vector Search query against `nih_reference.kb_chunks`'s embedding column — `retrieve()`'s
  signature and BM25/RRF logic do not need to change.
