"""Build the knowledge-vault RAG index: chunk, embed, write parquet + Delta.

Where this sits in the flow:
    qih_telecom_synthetic_v1/knowledge_vault/*.md (read-only) +
    knowledge_extra/*.md (project-owned, committed) -> nih.rag.chunker ->
    [this script] -> data/kb/kb_chunks.parquet (gitignored) and the Delta
    table dbx_migration_poc.nih_reference.kb_chunks ->
    nih.rag.retriever / nih.tools.knowledge.

What it does:
    Reads each vault directory's `_doc_index.csv` and every `KV-*.md` file it
    names (never writes into `qih_telecom_synthetic_v1/` -- that reference
    pack is read-only, per CLAUDE.md hard rule 1; `knowledge_extra/` is new
    project content and is committed normally), chunks each document by
    heading/table-row (`nih.rag.chunker`), embeds any chunk whose
    content_hash isn't already embedded in the previous parquet (cheap
    rebuilds), and writes the result to a local parquet file and a Delta
    table. Run via `just build-kb`.

Key domain notes:
    - If no embedder is available (no API key, no network) or an embedding
      batch fails, affected chunks are written with `embedding = None` and a
      warning is printed -- `nih.rag.retriever` falls back to BM25-only for
      an index built (or partially built) this way, so the offline demo
      still produces a usable index.
    - The Delta write is intentionally script-local, not a `nih.data` write
      path: it opens its own short-lived `databricks-sql-connector`
      connection (reusing `DatabricksBackend`'s OAuth-profile auth, not its
      read-only-guarded `query()`) to run one `CREATE OR REPLACE TABLE`. This
      is the only write the backend makes; see docs/adr/0002-rag-design.md.
    - The staging parquet is uploaded into the existing
      `nih_reference.kb_docs` Unity Catalog volume (created by
      databricks/notebooks/00_setup_schemas_volumes.py), under a `_build/`
      subfolder -- no new volume is created.
"""

from __future__ import annotations

import argparse
import csv
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd

from nih.config.constants import (
    EMBEDDING_BATCH_SIZE,
    KB_CHUNKS_FILENAME,
    KB_CHUNKS_SCHEMA,
    KB_CHUNKS_TABLE,
    KB_CHUNKS_VOLUME_PATH,
)
from nih.config.logging import setup_logging
from nih.config.settings import Settings, get_settings
from nih.llm.factory import Embedder, get_embedder
from nih.rag.chunker import Chunk, chunk_markdown_doc, chunk_search_text

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_VAULT_DIRS = [
    _REPO_ROOT / "qih_telecom_synthetic_v1" / "knowledge_vault",
    _REPO_ROOT / "knowledge_extra",
]
_CHUNK_COLUMNS = [
    "chunk_id",
    "doc_id",
    "title",
    "doc_type",
    "owner",
    "doc_date",
    "section_path",
    "text",
    "content_hash",
]


def _read_doc_index(vault_dir: Path) -> list[dict[str, str]]:
    """Read `_doc_index.csv`'s rows (handles the comma-in-title quoted field)."""
    with (vault_dir / "_doc_index.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def build_all_chunks(vault_dirs: list[Path]) -> list[Chunk]:
    """Chunk every document named in each vault directory's `_doc_index.csv`.

    Args:
        vault_dirs: One or more vault directories, each with its own
            `_doc_index.csv` -- e.g. the read-only
            `qih_telecom_synthetic_v1/knowledge_vault/` and the
            project-owned `knowledge_extra/`.

    Returns:
        Every chunk across every document, `vault_dirs` in order, each
        directory's own `_doc_index.csv` row order within it.
    """
    chunks: list[Chunk] = []
    for vault_dir in vault_dirs:
        for row in _read_doc_index(vault_dir):
            raw_markdown = (vault_dir / row["file_name"]).read_text(encoding="utf-8")
            doc_date = datetime.strptime(row["doc_date"], "%Y-%m-%d").date()
            chunks.extend(
                chunk_markdown_doc(
                    doc_id=row["doc_id"],
                    title=row["title"],
                    doc_type=row["doc_type"],
                    owner=row["owner"],
                    doc_date=doc_date,
                    raw_markdown=raw_markdown,
                )
            )
    return chunks


def _load_embedding_cache(parquet_path: Path) -> dict[str, list[float]]:
    """Map `content_hash -> embedding` from a previous build, if one exists."""
    if not parquet_path.exists():
        return {}
    previous = pd.read_parquet(parquet_path, engine="pyarrow")
    if "embedding" not in previous.columns:
        return {}
    cached = previous[previous["embedding"].notna()]
    return {
        str(row["content_hash"]): list(row["embedding"])
        for _, row in cached[["content_hash", "embedding"]].iterrows()
    }


def embed_chunks(
    chunks: list[Chunk], embedder: Embedder | None, cache: dict[str, list[float]]
) -> tuple[list[list[float] | None], list[str]]:
    """Embed chunks not already in `cache`, batching, tolerating batch failures.

    Args:
        chunks: Every chunk to embed (in the order to return embeddings for).
        embedder: `None` forces BM25-only (every embedding is `None`).
        cache: `content_hash -> embedding` reused from a previous build.

    Returns:
        `(embeddings, warnings)`: one embedding (or `None`) per chunk, same
        order as `chunks`, and any human-readable fallback warnings.
    """
    warnings: list[str] = []
    if embedder is None:
        warnings.append("no embedder configured: writing a BM25-only index")
        return [None] * len(chunks), warnings

    to_embed = [c for c in chunks if c.content_hash not in cache]
    newly_embedded: dict[str, list[float]] = {}
    logger.info(
        "embedding %d new/changed chunk(s), reusing %d cached",
        len(to_embed),
        len(chunks) - len(to_embed),
    )

    for start in range(0, len(to_embed), EMBEDDING_BATCH_SIZE):
        batch = to_embed[start : start + EMBEDDING_BATCH_SIZE]
        try:
            vectors = embedder.embed(
                [chunk_search_text(c.title, c.section_path, c.text) for c in batch]
            )
        except Exception as exc:  # noqa: BLE001 - a batch failure must not abort the build
            logger.warning("embedding batch failed, leaving it BM25-only", exc_info=exc)
            warnings.append(
                f"embedding batch of {len(batch)} chunk(s) failed "
                f"({type(exc).__name__}: {exc}); those chunks are BM25-only"
            )
            continue
        for chunk, vector in zip(batch, vectors, strict=True):
            newly_embedded[chunk.content_hash] = vector

    embeddings: list[list[float] | None] = [
        cache.get(c.content_hash) or newly_embedded.get(c.content_hash) for c in chunks
    ]
    missing = sum(1 for e in embeddings if e is None)
    if missing:
        warnings.append(f"{missing} of {len(chunks)} chunk(s) have no embedding (BM25-only)")
    return embeddings, warnings


def _write_parquet(
    chunks: list[Chunk], embeddings: list[list[float] | None], out_path: Path
) -> pd.DataFrame:
    """Build the chunk+embedding DataFrame and write it to `out_path`."""
    records = [c.model_dump() for c in chunks]
    for record, embedding in zip(records, embeddings, strict=True):
        record["embedding"] = embedding
    frame = pd.DataFrame(records, columns=[*_CHUNK_COLUMNS, "embedding"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(out_path, engine="pyarrow", index=False)
    return frame


def write_delta_table(settings: Settings, parquet_path: Path) -> None:
    """Upload the parquet to a UC volume, then `CREATE OR REPLACE TABLE` from it.

    Intentionally bypasses `nih.data`'s read-only guard (DDL is never allowed
    through `DataBackend.query`) -- this is the one write the backend makes,
    confined to this script. See docs/adr/0002-rag-design.md.
    """
    from databricks.sdk import WorkspaceClient

    from nih.data.databricks import DatabricksBackend

    catalog = settings.databricks_catalog
    volume_file_path = f"/Volumes/{catalog}/{KB_CHUNKS_VOLUME_PATH}/{KB_CHUNKS_FILENAME}"

    workspace_client = WorkspaceClient(profile=settings.databricks_profile)
    with parquet_path.open("rb") as handle:
        workspace_client.files.upload(volume_file_path, handle, overwrite=True)
    logger.info("uploaded %s -> %s", parquet_path, volume_file_path)

    backend = DatabricksBackend(settings)
    try:
        connection = backend._connect()  # noqa: SLF001 - intentional DDL bypass, see docstring
        ddl = (
            f"CREATE OR REPLACE TABLE `{catalog}`.`{KB_CHUNKS_SCHEMA}`.`{KB_CHUNKS_TABLE}` AS "
            f"SELECT * FROM read_files('{volume_file_path}', format => 'parquet')"
        )
        with connection.cursor() as cursor:
            cursor.execute(ddl)
        logger.info("wrote Delta table %s.%s.%s", catalog, KB_CHUNKS_SCHEMA, KB_CHUNKS_TABLE)
    finally:
        backend.close()


def build_kb_index(
    *,
    settings: Settings | None = None,
    vault_dirs: list[Path] | None = None,
    skip_databricks_write: bool = False,
) -> dict[str, object]:
    """Build and write the knowledge-vault index end to end.

    Args:
        settings: Application settings. Defaults to `get_settings()`.
        vault_dirs: Vault directories to index. Defaults to
            `_DEFAULT_VAULT_DIRS` (the read-only reference pack plus the
            project-owned `knowledge_extra/`).
        skip_databricks_write: If true, write only the local parquet.

    Returns:
        A summary dict: doc/chunk counts, embedding mode, and any warnings.
    """
    settings = settings or get_settings()
    vault_dirs = vault_dirs or _DEFAULT_VAULT_DIRS
    out_path = Path(settings.kb_index_dir) / KB_CHUNKS_FILENAME

    doc_rows = [row for vault_dir in vault_dirs for row in _read_doc_index(vault_dir)]
    chunks = build_all_chunks(vault_dirs)
    cache = _load_embedding_cache(out_path)

    try:
        embedder: Embedder | None = get_embedder(settings)
    except Exception as exc:  # noqa: BLE001 - offline/no-key fallback must not raise
        logger.warning("no embedder available, building a BM25-only index", exc_info=exc)
        embedder = None

    embeddings, warnings = embed_chunks(chunks, embedder, cache)
    _write_parquet(chunks, embeddings, out_path)
    logger.info("wrote %d chunk(s) from %d document(s) -> %s", len(chunks), len(doc_rows), out_path)

    if not skip_databricks_write:
        write_delta_table(settings, out_path)

    for warning in warnings:
        logger.warning(warning)

    return {
        "doc_count": len(doc_rows),
        "chunk_count": len(chunks),
        "embedded_count": sum(1 for e in embeddings if e is not None),
        "warnings": warnings,
        "out_path": str(out_path),
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-databricks-write",
        action="store_true",
        help="Write only the local parquet; skip the Delta table write.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint: `uv run python scripts/build_kb_index.py [...]`."""
    args = _parse_args(argv)
    setup_logging(get_settings().log_level)

    summary = build_kb_index(skip_databricks_write=args.skip_databricks_write)
    logger.info(
        "build complete: %d doc(s), %d chunk(s), %d embedded, %d warning(s)",
        summary["doc_count"],
        summary["chunk_count"],
        summary["embedded_count"],
        len(summary["warnings"]),  # type: ignore[arg-type]
    )


if __name__ == "__main__":
    main()
