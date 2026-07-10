"""Cross-encoder re-ranker for retrieval candidates.

Design §7.6: uses ``ms-marco-MiniLM-L-6-v2`` cross-encoder to re-rank
candidate documents and keeps the top ``RERANK_TOP_K`` results.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from langchain_core.documents import Document

from config.settings import settings

if TYPE_CHECKING:
    from sentence_transformers import CrossEncoder

logger = logging.getLogger(__name__)

# Lazy-loaded singleton — cross-encoder models are ~500 MB, load once
_model: CrossEncoder | None = None  # type: ignore[no-redef]
_MODEL_NAME = "cross-encoder/ms-marco-MiniLM-L-6-v2"


def _get_model() -> CrossEncoder:
    """Return the lazy-loaded cross-encoder singleton."""
    global _model
    if _model is None:
        from sentence_transformers import CrossEncoder  # noqa: PLC0415

        logger.info("Loading cross-encoder %s …", _MODEL_NAME)
        _model = CrossEncoder(_MODEL_NAME)
        logger.info("Cross-encoder ready")
    return _model


def rerank(
    query: str,
    candidates: list[Document],
    top_k: int | None = None,
) -> list[Document]:
    """Re-rank candidate documents by relevance to the query.

    Computes relevance scores for each (query, candidate) pair using the
    cross-encoder and returns the top ``top_k`` documents sorted by score.

    Args:
        query: The user's natural-language query.
        candidates: Candidate documents from vector retrieval.
        top_k: Number of top documents to keep (defaults to
            ``settings.RERANK_TOP_K``).

    Returns:
        Re-ranked list of at most ``top_k`` Documents, ordered
        highest-score first.
    """
    if not candidates:
        return []

    top_k = top_k or settings.RERANK_TOP_K
    top_k = min(top_k, len(candidates))

    model = _get_model()

    # Build sentence pairs for the cross-encoder
    pairs = [(query, doc.page_content) for doc in candidates]
    scores: list[float] = model.predict(pairs).tolist()  # type: ignore[union-attr]

    # Pair each candidate with its score, sort descending, take top_k
    ranked = sorted(zip(candidates, scores), key=lambda x: x[1], reverse=True)
    result = [doc for doc, _score in ranked[:top_k]]

    logger.info(
        "Reranked %d candidates → %d; top score=%.3f",
        len(candidates),
        len(result),
        ranked[0][1] if ranked else 0.0,
    )
    return result
