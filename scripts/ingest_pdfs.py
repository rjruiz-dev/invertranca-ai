#!/usr/bin/env python3
"""Ingest course PDFs into the ChromaDB vector store.

Design §7: full pipeline — load → chunk → embed → store → (optional) verify.

Usage::

    python scripts/ingest_pdfs.py /path/to/pdfs
    python scripts/ingest_pdfs.py /path/to/pdfs --verify "¿Qué es una caución?"
"""

import argparse
import logging
import sys
from pathlib import Path

# Ensure the project root is on sys.path when run directly
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config.logging_config import setup_logging  # noqa: E402
from retrieval.embedder import get_embedder  # noqa: E402
from retrieval.ingest import load_pdfs, split_documents  # noqa: E402
from retrieval.vector_store import add_documents, search  # noqa: E402

setup_logging()
logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the ingestion CLI."""
    parser = argparse.ArgumentParser(
        description="Ingest course PDFs into ChromaDB",
    )
    parser.add_argument(
        "pdf_dir",
        help="Path to directory containing PDF files",
    )
    parser.add_argument(
        "--verify",
        metavar="QUERY",
        default=None,
        help="Run a verification query after ingestion (e.g. '¿Qué es una caución?')",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=None,
        help="Override MAX_CHUNK_TOKENS for this run",
    )
    parser.add_argument(
        "--chunk-overlap",
        type=int,
        default=None,
        help="Override CHUNK_OVERLAP for this run",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help=(
            "Borra la colección antes de ingerir. Necesario al cambiar el modelo "
            "de embeddings: los vectores viejos no son comparables con los nuevos"
        ),
    )
    return parser


def main() -> None:
    """Entry point: parse args and run the full ingestion pipeline."""
    parser = build_parser()
    args = parser.parse_args()

    pdf_dir = Path(args.pdf_dir)
    if not pdf_dir.is_dir():
        logger.error("PDF directory does not exist: %s", pdf_dir)
        sys.exit(1)

    # ── Step 0: Reset (optional) ──────────────────────────────────────
    # Reingerir sin borrar reemplaza los chunks de cada PDF que se vuelva a
    # procesar, pero deja los de cualquier documento ausente con vectores
    # del modelo anterior. Mezclados, la búsqueda degrada sin dar error.
    if args.reset:
        from retrieval.vector_store import reset_collection

        logger.info("═══ Step 0: Resetting collection ═══")
        reset_collection()
        logger.info("Collection cleared — every document will be re-embedded.")

    # ── Step 1: Load ──────────────────────────────────────────────────
    logger.info("═══ Step 1: Loading PDFs from %s ═══", pdf_dir)
    docs = load_pdfs(str(pdf_dir))
    if not docs:
        logger.warning("No documents loaded — check the directory path.")
        sys.exit(0)
    logger.info("Loaded %d pages across all PDFs.", len(docs))

    # ── Step 2: Chunk ─────────────────────────────────────────────────
    logger.info("═══ Step 2: Chunking ═══")
    chunks = split_documents(docs, args.chunk_size, args.chunk_overlap)
    logger.info("Created %d chunks.", len(chunks))

    # ── Step 3: Embed ─────────────────────────────────────────────────
    logger.info("═══ Step 3: Initialising embedder ═══")
    embedder = get_embedder()
    logger.info("Embedder ready: %s", type(embedder).__name__)

    # ── Step 4: Store ─────────────────────────────────────────────────
    logger.info("═══ Step 4: Storing in ChromaDB ═══")
    count = add_documents(chunks, embedder)
    logger.info("Stored %d chunks in collection.", count)

    # ── Step 5: Verify (optional) ─────────────────────────────────────
    if args.verify:
        logger.info("═══ Step 5: Verification query ═══")
        results = search(args.verify, embedder)
        if results:
            for i, doc in enumerate(results, 1):
                src = doc.metadata.get("source", "unknown")
                pg = doc.metadata.get("page", "?")
                snippet = doc.page_content[:120].replace("\n", " ")
                logger.info("  #%d  [%s · p. %s]  %s…", i, src, pg, snippet)
        else:
            logger.warning("No results for query: %s", args.verify)

    logger.info("═══ Ingestion complete ═══")


if __name__ == "__main__":
    main()
