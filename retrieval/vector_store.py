"""ChromaDB vector store: storage, retrieval, and collection management.

Design §7.4-7.5: connects to the ChromaDB HTTP service, manages the
``invertranca_course`` collection, and provides add/search helpers.
Duplicate ingestion is idempotent (existing chunks for the same source
are replaced).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from pathlib import Path

import chromadb
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from config.settings import settings
from retrieval.embedder import active_embedding_model_id

logger = logging.getLogger(__name__)

# Module-level client singleton for reuse within the same process
_client: chromadb.HttpClient | None = None
_collection: Chroma | None = None


class PartialDeletionError(RuntimeError):
    """Raised when :func:`delete_sources` deleted some sources but not all.

    Carries the partial count so the caller can tell the user what actually
    happened. Without it, a mid-loop failure would be indistinguishable
    from "nothing was deleted", and the collection would be left in a state
    the user was never told about.
    """

    def __init__(self, deleted: int, failed_sources: list[str]) -> None:
        self.deleted = deleted
        self.failed_sources = failed_sources
        super().__init__(
            f"deleted {deleted} chunks before failing on: {', '.join(failed_sources)}"
        )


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
    record_embedding_model()
    logger.info(
        "Added %d chunks to collection '%s'",
        len(ids),
        settings.CHROMA_COLLECTION,
    )
    return len(ids)


# How many records to pull per metadata page. Metadata-only reads are
# small, so a page this size keeps the number of round-trips low while
# still bounding the size (and the latency) of any single request.
_METADATA_PAGE_SIZE = 500


def _get_native_collection():
    """Return the raw ChromaDB collection for metadata-only reads.

    Used instead of the LangChain wrapper because listing or deleting by
    metadata needs no embedding function.

    Deliberately does NOT swallow connection or lookup errors: it raises.
    Degrading here would make "the vector store is down" indistinguishable
    from "the collection is empty" — ``GET /library/topics`` would answer
    ``ok: true`` with zero topics and the UI would tell the user to ingest
    documents they already have. Each caller decides whether to degrade,
    and every current one does so explicitly:
    ``api.main.library_topics`` reports ``ok: false``,
    ``scripts.demo.describe_destructive_effects`` skips that one check, and
    ``scripts.demo.cleanup_fixture_chunks`` prints an actionable message.
    """
    client = _get_client()
    return client.get_or_create_collection(name=settings.CHROMA_COLLECTION)


_MODEL_KEY = "embedding_model"


def record_embedding_model() -> None:
    """Stamp the collection with the model that produced its vectors.

    Called after indexing. Lets :func:`embedding_model_mismatch` detect the
    one failure in this pipeline that raises nothing and looks like a bad
    answer: querying with a different model than the one that indexed.
    """
    model_id = active_embedding_model_id()
    if not model_id:
        return

    try:
        collection = _get_native_collection()
        metadata = dict(collection.metadata or {})
        if metadata.get(_MODEL_KEY) != model_id:
            metadata[_MODEL_KEY] = model_id
            collection.modify(metadata=metadata)
            logger.info("Collection stamped with embedding model %s", model_id)
    except Exception as exc:
        # Nunca romper una ingesta exitosa por no poder anotar el modelo.
        logger.warning("Could not record the embedding model: %s", exc)


def reset_collection() -> None:
    """Drop the collection so the next ingestion rebuilds it from scratch.

    Needed when the embedding model changes: re-ingesting without this only
    replaces the chunks of the PDFs processed again, leaving anything else
    with vectors from the previous model in the same collection.
    """
    global _collection

    client = _get_client()
    try:
        client.delete_collection(name=settings.CHROMA_COLLECTION)
        logger.info("Deleted collection '%s'", settings.CHROMA_COLLECTION)
    except Exception as exc:
        logger.info(
            "Collection '%s' could not be deleted (may not exist yet): %s",
            settings.CHROMA_COLLECTION,
            exc,
        )

    # El wrapper cacheado apunta a la colección borrada.
    _collection = None


def embedding_model_mismatch() -> tuple[str, str] | None:
    """Return ``(indexed_with, querying_with)`` when they differ.

    ``None`` means they agree, the collection predates the stamp, or the
    check could not run — never a false alarm. Vectors from two models are
    not comparable, so a mismatch means retrieval silently returns
    unrelated passages: no exception, no empty result, just wrong answers.
    """
    current = active_embedding_model_id()
    if not current:
        return None

    try:
        collection = _get_native_collection()
        indexed_with = (collection.metadata or {}).get(_MODEL_KEY)
    except Exception:
        return None

    if indexed_with and indexed_with != current:
        return indexed_with, current
    return None


def _iter_metadatas(collection) -> Iterator[dict]:
    """Yield every non-empty metadata dict in *collection*, one page at a time.

    Deliberately paginated. A single unbounded ``collection.get()`` over a
    whole collection is what produced a real ``httpcore.ReadTimeout`` on
    ``GET /library/topics`` once enough documents were ingested — the
    request grew with the collection until it exceeded the client timeout.
    Paging keeps each request bounded regardless of collection size.
    """
    offset = 0
    while True:
        result = collection.get(
            include=["metadatas"], limit=_METADATA_PAGE_SIZE, offset=offset
        )
        metadatas = result.get("metadatas") or []
        if not metadatas:
            return

        yield from (meta for meta in metadatas if meta)

        # A short page means we reached the end; no extra request needed.
        if len(metadatas) < _METADATA_PAGE_SIZE:
            return
        offset += _METADATA_PAGE_SIZE


def list_sources() -> list[str]:
    """Return the sorted list of distinct ``source`` metadata values.

    Used by ``GET /library/topics`` so the UI can show which documents are
    actually ingested, without hardcoding any demo-specific topic list.

    Returns:
        Sorted list of distinct ``source`` values (e.g. PDF filenames).
        Empty list if the collection exists but holds nothing.

    Raises:
        Exception: if ChromaDB is unreachable. Callers must decide how to
            degrade — see :func:`_get_native_collection`.
    """
    collection = _get_native_collection()

    return sorted(
        {
            meta["source"]
            for meta in _iter_metadatas(collection)
            if "source" in meta
        }
    )


def count_chunks_by_source() -> dict[str, int]:
    """Return a ``{source: chunk_count}`` map for the whole collection.

    Like :func:`list_sources`, this uses the native client (no embedding
    function needed) and tolerates a missing/empty collection by returning
    an empty mapping. Used by ``scripts/demo.py`` to tell the user exactly
    what is already indexed before it writes anything.

    Returns:
        Mapping of ``source`` metadata value to how many chunks carry it.
        Empty dict if the collection exists but holds nothing.

    Raises:
        Exception: if ChromaDB is unreachable — the caller
            (``describe_destructive_effects``) treats that as "check not
            performed", never as "collection is empty".
    """
    collection = _get_native_collection()

    counts: dict[str, int] = {}
    for meta in _iter_metadatas(collection):
        if "source" in meta:
            counts[meta["source"]] = counts.get(meta["source"], 0) + 1
    return counts


def delete_sources(sources: list[str]) -> int:
    """Delete every chunk whose ``source`` metadata is in *sources*.

    Mirrors the per-source deletion :func:`add_documents` already performs
    before re-indexing, but exposed on its own and without requiring an
    embedder, so callers can *remove* indexed documents without adding
    replacements. Used by ``scripts/demo.py --cleanup`` to undo a fixture
    ingestion, leaving any other indexed document untouched.

    Args:
        sources: ``source`` metadata values to remove.

    Returns:
        Total number of chunks deleted.
    """
    if not sources:
        return 0

    collection = _get_native_collection()

    deleted = 0
    failed: list[str] = []
    for source in sorted(set(sources)):
        # Same query shape ``add_documents`` already uses against a live
        # server — ``ids`` always come back, so no ``include`` is needed.
        try:
            existing = collection.get(where={"source": source})
            ids = existing.get("ids") or []
            if not ids:
                logger.debug(
                    "No chunks indexed for source %s — nothing to delete", source
                )
                continue
            collection.delete(ids=ids)
        except Exception:
            # Per-source tolerance, mirroring ``add_documents``: one failing
            # source must not discard the count of what was already deleted,
            # which the caller needs to report accurate partial progress.
            logger.exception("Failed to delete chunks for source %s", source)
            failed.append(source)
            continue

        deleted += len(ids)
        logger.info("Deleted %d chunks for source %s", len(ids), source)

    if failed:
        raise PartialDeletionError(deleted=deleted, failed_sources=failed)

    return deleted


# ── topic grouping (demo completo — Fase 3, agrupado por carpeta) ──────────

_NUMERIC_PREFIX_RE = re.compile(r"^(\d+)-")

# Bucket for sources ingested without a subfolder (directly in the
# ingestion root). Intentionally generic — never a domain-specific label.
_DEFAULT_CATEGORY = "General"


def _prettify_category(folder_name: str) -> str:
    """Turn a raw folder name into a human-friendly category label.

    Purely mechanical, domain-agnostic string transformation — it works
    for any folder naming convention, not just this course's:

    1. Strips a leading numeric prefix (e.g. ``"03-"``), if present.
    2. Replaces ``-``/``_`` separators with spaces.
    3. Title-cases the result.

    Args:
        folder_name: Raw folder name (e.g. ``"03-bonos-hard-dollar"``).

    Returns:
        Prettified label, e.g. ``"Bonos Hard Dollar"``.
    """
    name = _NUMERIC_PREFIX_RE.sub("", folder_name)
    name = name.replace("-", " ").replace("_", " ").strip()
    return name.title()


def _category_key(source: str) -> str:
    """Return the raw (un-prettified) category for a ``source`` path.

    The category is the immediate parent folder of the source, taken
    from the ``source`` metadata written at ingest time (see
    ``retrieval/ingest.py::load_pdfs``, which already stores the path
    relative to the ingestion root). Sources with no subfolder — i.e.
    ingested directly in the root — fall into the generic
    :data:`_DEFAULT_CATEGORY` bucket.

    Args:
        source: The ``source`` metadata value (e.g.
            ``"03-bonos-hard-dollar/03-01 - Intro.pdf"`` or
            ``"sample-curso.pdf"``).

    Returns:
        Raw folder name, or :data:`_DEFAULT_CATEGORY` if there is none.
    """
    parent = Path(source).parent
    if parent == Path("."):
        return _DEFAULT_CATEGORY
    return parent.as_posix()


def _category_sort_key(raw_category: str) -> tuple[int, int, str]:
    """Sort key used to order categories.

    Ordering rules (see plan "demo completo" design decision):

    - Folders with a numeric prefix (``"NN-..."``) sort first, ordered by
      that number.
    - Folders without a numeric prefix sort next, alphabetically.
    - The default :data:`_DEFAULT_CATEGORY` ("General") bucket is pinned
      to the very end, after every other category — it's a generic
      catch-all for un-categorized content, so it makes sense to show
      specific topic areas first and the leftover bucket last.
    """
    match = _NUMERIC_PREFIX_RE.match(raw_category)
    if match:
        return (0, int(match.group(1)), raw_category)
    if raw_category == _DEFAULT_CATEGORY:
        return (2, 0, raw_category)
    return (1, 0, raw_category)


def list_topics_grouped() -> list[dict[str, str | list[str]]]:
    """Return ingested topics grouped by source folder (category).

    Groups the flat, distinct ``source`` values from :func:`list_sources`
    by their parent folder, so the UI can render one group per course
    section instead of one giant flat list. Fully generic: the category
    label is whatever the folder is named — nothing here hardcodes any
    course-specific category name.

    Returns:
        List of ``{"category": str, "topics": list[str]}`` dicts, ordered
        per :func:`_category_sort_key`. Topics inside each group are
        filenames without extension/path, alphabetically sorted. Empty
        list if nothing is ingested.
    """
    sources = list_sources()

    groups: dict[str, list[str]] = {}
    for source in sources:
        raw_category = _category_key(source)
        groups.setdefault(raw_category, []).append(Path(source).stem)

    ordered_raw_categories = sorted(groups.keys(), key=_category_sort_key)
    return [
        {"category": _prettify_category(raw), "topics": sorted(groups[raw])}
        for raw in ordered_raw_categories
    ]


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
