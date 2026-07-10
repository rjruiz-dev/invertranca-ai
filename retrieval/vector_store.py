"""ChromaDB vector store: storage, retrieval, and collection management.

Design §7.4-7.5: connects to the ChromaDB HTTP service, manages the
``invertranca_course`` collection, and provides add/search helpers.
Duplicate ingestion is idempotent (existing chunks for the same source
are replaced).
"""

from __future__ import annotations

import logging

import chromadb
from langchain_community.vectorstores.chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from config.settings import settings

logger = logging.getLogger(__name__)

# Module-level client singleton for reuse within the same process
_client: chromadb.HttpClient | None = None
_collection: Chroma | None = None


def _get_client() -> chromadb.HttpClient:
    """Return (or create) a ChromaDB HTTP client.

    The connection parameters come from :attr:`settings.CHROMA_HOST` and
    :attr:`settings.CHROMA_PORT`.  A heartbeat call verifies the connection
    on first use.
    """
    global _client
    if _client is None:
        logger.info(
            "Connecting to ChromaDB at %s:%d …",
            settings.CHROMA_HOST,
            settings.CHROMA_PORT,
        )
        _client = chromadb.HttpClient(
            host=settings.CHROMA_HOST,
            port=settings.CHROMA_PORT,
        )
        _client.heartbeat()
        logger.info("ChromaDB heartbeat OK")
    return _client


def get_collection(embedder: Embeddings) -> Chroma:
    """Get or create the LangChain Chroma collection.

    The collection name is :attr:`settings.CHROMA_COLLECTION` (default
    ``invertranca_course``).  The embedder is used for query-time
    embedding; ingest-time embedding is handled by :func:`add_documents`.

    Args:
        embedder: The embedding function to use for queries.

    Returns:
        A configured ``Chroma`` instance wrapping the collection.
    """
    global _collection
    client = _get_client()
    if _collection is None:
        _collection = Chroma(
            client=client,
            collection_name=settings.CHROMA_COLLECTION,
            embedding_function=embedder,
        )
    return _collection


def add_documents(docs: list[Document], embedder: Embeddings) -> int:
    """Index documents into the vector store.

    Duplicate ingestion is handled by clearing existing documents whose
    ``source`` metadata matches any source in the new batch.  This ensures
    idempotent re-ingestion per the spec.

    Args:
        docs: Chunked documents to index.
        embedder: Embedding function for computing vectors.

    Returns:
        Number of document chunks added.
    """
    if not docs:
        logger.info("No documents to add — skipping")
        return 0

    collection = get_collection(embedder)

    # ── Remove existing chunks for the same source files ──────────────
    sources = {doc.metadata["source"] for doc in docs if "source" in doc.metadata}
    for source in sorted(sources):
        try:
            existing = collection.get(where={"source": source})
            if existing and existing["ids"]:
                logger.info(
                    "Removing %d existing chunks for %s",
                    len(existing["ids"]),
                    source,
                )
                collection.delete(ids=existing["ids"])
        except Exception:
            logger.debug(
                "No existing documents for %s (collection may be empty)", source
            )

    # ── Add new chunks ────────────────────────────────────────────────
    ids = collection.add_documents(docs)
    logger.info(
        "Added %d chunks to collection '%s'",
        len(ids),
        settings.CHROMA_COLLECTION,
    )
    return len(ids)


def search(
    query: str,
    embedder: Embeddings,
    k: int | None = None,
) -> list[Document]:
    """Retrieve top-k document chunks for a query.

    Args:
        query: Natural-language query string.
        embedder: Embedding function for vectorizing the query.
        k: Number of results (defaults to ``settings.RETRIEVAL_K``).

    Returns:
        List of Documents ordered by decreasing similarity.
    """
    k = k or settings.RETRIEVAL_K
    collection = get_collection(embedder)
    results = collection.similarity_search(query, k=k)
    logger.info("Retrieved %d documents for query: %.60s", len(results), query)
    return results
