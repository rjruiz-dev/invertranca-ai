"""Embedding provider: Gemini primary, HuggingFace sentence-transformers fallback.

Design §7.3: tries Google Gemini embeddings first; if the API key is missing
or the call fails, falls back to a local HuggingFace model.  The embedder
instance is cached after the first successful creation.
"""

from __future__ import annotations

import logging

from langchain_core.embeddings import Embeddings

from config.settings import settings

logger = logging.getLogger(__name__)

# Cache the successful embedder so we don't retry failures every time
_embedder: Embeddings | None = None


def get_embedder() -> Embeddings:
    """Return a configured embedding model.

    Resolution order:

    1. Gemini (``GEMINI_API_KEY`` required).
    2. HuggingFace local model (``sentence-transformers/all-MiniLM-L6-v2``).

    The result is cached in-process; subsequent calls return the same instance.

    Returns:
        A ready-to-use ``Embeddings`` instance.

    Raises:
        RuntimeError: If neither provider can be configured.
    """
    global _embedder
    if _embedder is not None:
        return _embedder

    # ── Try Gemini ────────────────────────────────────────────────────
    if settings.GEMINI_API_KEY:
        try:
            from langchain_google_genai import GoogleGenerativeAIEmbeddings  # noqa: PLC0415

            logger.info(
                "Creating Gemini embedder (model=%s) …",
                settings.GEMINI_EMBEDDING_MODEL,
            )
            _embedder = GoogleGenerativeAIEmbeddings(
                model=settings.GEMINI_EMBEDDING_MODEL,
                google_api_key=settings.GEMINI_API_KEY,
            )
            # Smoke-test: embedding dimension should be 768
            _embedder.embed_query("smoke test")
            logger.info("Gemini embedder ready")
            return _embedder
        except Exception as exc:
            logger.warning(
                "Gemini embedder unavailable: %s — falling back to HuggingFace",
                exc,
            )

    # ── Fallback: HuggingFace ─────────────────────────────────────────
    try:
        from langchain_community.embeddings import HuggingFaceEmbeddings  # noqa: PLC0415

        logger.info(
            "Creating HuggingFace embedder (model=%s) …",
            settings.HF_EMBEDDING_MODEL,
        )
        model_kwargs: dict = {}
        if settings.HF_TOKEN:
            model_kwargs["token"] = settings.HF_TOKEN
        _embedder = HuggingFaceEmbeddings(
            model_name=settings.HF_EMBEDDING_MODEL,
            model_kwargs=model_kwargs if model_kwargs else None,  # type: ignore[arg-type]
        )
        # Warm up: load the model eagerly
        _embedder.embed_query("smoke test")
        logger.info("HuggingFace embedder ready")
        return _embedder
    except Exception as exc:
        raise RuntimeError(
            "No embedding provider available. "
            "Set GEMINI_API_KEY or ensure HuggingFace models can be downloaded."
        ) from exc
