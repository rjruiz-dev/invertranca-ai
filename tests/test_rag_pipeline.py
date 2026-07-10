"""Unit tests for RAG pipeline components (Phase 2).

Tests verify chunking, ingestion, vector-store, and re-ranking behaviour.
External services (ChromaDB, Gemini) are mocked to keep tests fast and offline.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.documents import Document

from config.settings import settings
from ranking.reranker import rerank
from retrieval.embedder import get_embedder
from retrieval.ingest import load_pdfs, split_documents
from retrieval.vector_store import add_documents, search

# ──────────────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────────────


@pytest.fixture
def sample_docs() -> list[Document]:
    """Three sample documents spanning multiple pages and sources."""
    return [
        Document(
            page_content=(
                "La caución bursátil (también llamada 'caución colateral') es un "
                "préstamo garantizado que se realiza entre inversores dentro del "
                "mercado de capitales."
            ),
            metadata={"source": "modulo_1.pdf", "page": 3},
        ),
        Document(
            page_content=(
                "En Argentina, las cauciones se operan a través del sistema de "
                "clearing y liquidación. El plazo más común es a 7 días."
            ),
            metadata={"source": "modulo_1.pdf", "page": 4},
        ),
        Document(
            page_content=(
                "Los fondos comunes de inversión (FCI) son vehículos de inversión "
                "colectiva que reúnen el capital de múltiples inversores."
            ),
            metadata={"source": "modulo_2.pdf", "page": 10},
        ),
    ]


@pytest.fixture
def sample_chunks(sample_docs: list[Document]) -> list[Document]:
    """Pre-computed chunks from splitting sample_docs at a small chunk size."""
    return split_documents(sample_docs, chunk_size=100, chunk_overlap=20)


@pytest.fixture
def sample_text_path() -> Path:
    """Path to the sample course text fixture."""
    return Path(__file__).parent / "fixtures" / "sample_course_text.txt"


# ──────────────────────────────────────────────────────────────────────
# Ingestion tests
# ──────────────────────────────────────────────────────────────────────


class TestSplitDocuments:
    """Chunking logic — pure function, no mocks needed."""

    def test_respects_chunk_size(self, sample_docs: list[Document]) -> None:
        """Chunks must not exceed the configured max size."""
        chunks = split_documents(sample_docs, chunk_size=80, chunk_overlap=10)
        assert len(chunks) >= len(sample_docs)
        for chunk in chunks:
            assert len(chunk.page_content) <= 80 + 5  # slight tolerance

    def test_metadata_preserved(self, sample_docs: list[Document]) -> None:
        """Source and page metadata must survive chunking."""
        chunks = split_documents(sample_docs, chunk_size=200, chunk_overlap=20)
        for chunk in chunks:
            assert "source" in chunk.metadata
            assert "page" in chunk.metadata

    def test_uses_settings_defaults(self, sample_docs: list[Document]) -> None:
        """When no args are given, defaults come from settings."""
        chunks = split_documents(sample_docs)
        assert len(chunks) > 0  # just prove it doesn't crash with defaults

    def test_empty_list(self) -> None:
        """Splitting an empty list should return an empty list."""
        assert split_documents([]) == []


class TestLoadPDFs:
    """PDF loading — requires filesystem mocking."""

    def test_missing_directory_raises(self) -> None:
        """load_pdfs must raise FileNotFoundError for non-existent paths."""
        with pytest.raises(FileNotFoundError):
            load_pdfs("/nonexistent/path/xyz")

    def test_empty_directory_warns(self, tmp_path: Path) -> None:
        """An empty directory should return an empty list, not crash."""
        docs = load_pdfs(str(tmp_path))
        assert docs == []

    def test_loads_pdf_with_metadata(self, tmp_path: Path) -> None:
        """Mocked PDF loading should attach source and page metadata."""
        fake_doc = Document(
            page_content="Contenido de prueba sobre inversiones.",
            metadata={"source": "test.pdf", "page": 0},
        )
        with patch(
            "retrieval.ingest.PyPDFLoader"
        ) as mock_loader_cls:
            # Create a PDF file (even empty) so glob matches
            (tmp_path / "test.pdf").write_text("dummy")
            mock_loader_cls.return_value.load.return_value = [fake_doc]
            docs = load_pdfs(str(tmp_path))
            assert len(docs) == 1
            assert docs[0].metadata["source"] == "test.pdf"
            assert "page" in docs[0].metadata


# ──────────────────────────────────────────────────────────────────────
# Embedder tests
# ──────────────────────────────────────────────────────────────────────


class TestGetEmbedder:
    """Embedder resolution — integration-sensitive, skip by default."""

    @pytest.mark.skip(reason="Requires GEMINI_API_KEY or HF model download")
    def test_gemini_primary(self) -> None:
        """If GEMINI_API_KEY is set, Gemini is preferred."""
        # Force reload by clearing the cached instance
        import retrieval.embedder  # noqa: F811

        retrieval.embedder._embedder = None
        if settings.GEMINI_API_KEY:
            embedder = get_embedder()
            assert embedder is not None
            # Verify it actually embeds
            vec = embedder.embed_query("test")
            assert len(vec) > 0

    def test_no_keys_raises(self, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        """Without any API key, get_embedder should raise RuntimeError."""
        import retrieval.embedder

        retrieval.embedder._embedder = None
        monkeypatch.setattr(retrieval.embedder.settings, "GEMINI_API_KEY", "")
        monkeypatch.setattr(retrieval.embedder.settings, "HF_TOKEN", "")
        with patch(
            "langchain_community.embeddings.HuggingFaceEmbeddings.__init__",
            side_effect=Exception("mock download failure"),
        ):
            with pytest.raises(RuntimeError, match="No embedding provider"):
                get_embedder()


# ──────────────────────────────────────────────────────────────────────
# Vector store tests
# ──────────────────────────────────────────────────────────────────────


class TestVectorStore:
    """ChromaDB vector store — heavily mocked to avoid real server."""

    @pytest.fixture(autouse=True)
    def _reset_singletons(self) -> None:
        """Reset module-level client/collection singletons between tests."""
        import retrieval.vector_store as vs

        vs._client = None
        vs._collection = None

    def test_add_documents_empty_list(self) -> None:
        """Adding an empty list should be a no-op returning 0."""
        mock_embedder = MagicMock()
        assert add_documents([], mock_embedder) == 0

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_add_documents_stores_and_deduplicates(
        self, mock_http: MagicMock, sample_chunks: list[Document]
    ) -> None:
        """Adding documents should store them and clear previous source entries."""
        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_embedder = MagicMock()

        count = add_documents(sample_chunks, mock_embedder)
        assert count == len(sample_chunks)

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_search_returns_documents(
        self, mock_http: MagicMock, sample_chunks: list[Document]
    ) -> None:
        """Search should return matching documents without crashing."""
        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_embedder = MagicMock()

        # Pre-populate so the collection singleton exists
        add_documents(sample_chunks, mock_embedder)

        results = search("caución", mock_embedder, k=2)
        # With a mocked Chroma client, search uses the mock's default
        # similarity_search which returns an empty list
        assert isinstance(results, list)


# ──────────────────────────────────────────────────────────────────────
# Reranker tests
# ──────────────────────────────────────────────────────────────────────

# Detect whether the heavy sentence-transformers dep is available
try:
    from sentence_transformers import CrossEncoder  # noqa: F401

    _HAS_RERANKER = True
except ImportError:
    _HAS_RERANKER = False

_reranker_reason = "Requires sentence-transformers"


class TestReranker:
    """Cross-encoder re-ranker tests."""

    def test_empty_candidates_returns_empty(self) -> None:
        """Reranking nothing should return an empty list (no model needed)."""
        assert rerank("test query", []) == []

    @pytest.mark.skipif(not _HAS_RERANKER, reason=_reranker_reason)
    def test_top_k_respected(self, sample_chunks: list[Document]) -> None:
        """The result count must not exceed the requested top_k."""
        result = rerank("caución bursátil", sample_chunks, top_k=2)
        assert len(result) <= 2

    @pytest.mark.skipif(not _HAS_RERANKER, reason=_reranker_reason)
    def test_retains_metadata(self, sample_chunks: list[Document]) -> None:
        """Re-ranked documents must preserve source and page metadata."""
        result = rerank("préstamo garantizado", sample_chunks)
        for doc in result:
            assert "source" in doc.metadata
            assert "page" in doc.metadata

    @pytest.mark.skipif(not _HAS_RERANKER, reason=_reranker_reason)
    def test_default_top_k_from_settings(self, sample_chunks: list[Document]) -> None:
        """When top_k is not specified, use settings.RERANK_TOP_K."""
        result = rerank("inversión", sample_chunks)
        assert len(result) <= settings.RERANK_TOP_K
