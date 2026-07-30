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
        """PDF loading should attach source and page metadata."""
        (tmp_path / "test.pdf").write_text("dummy")

        mock_page = MagicMock()
        mock_page.extract_text.return_value = "Contenido de prueba sobre inversiones."
        mock_reader = MagicMock()
        mock_reader.pages = [mock_page]

        with patch("retrieval.ingest.PdfReader", return_value=mock_reader):
            docs = load_pdfs(str(tmp_path))
            assert len(docs) == 1
            assert docs[0].metadata["source"] == "test.pdf"
            assert docs[0].metadata["page"] == 1
            assert "Contenido de prueba" in docs[0].page_content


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
            "langchain_huggingface.HuggingFaceEmbeddings.__init__",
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

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_list_sources_returns_distinct_sorted(self, mock_http: MagicMock) -> None:
        """list_sources should dedupe and sort the ``source`` metadata values."""
        from retrieval.vector_store import list_sources

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {
            "metadatas": [
                {"source": "modulo_2.pdf", "page": 1},
                {"source": "modulo_1.pdf", "page": 1},
                {"source": "modulo_1.pdf", "page": 2},
                {"page": 3},  # missing "source" — must be ignored
            ]
        }
        mock_client.get_or_create_collection.return_value = mock_collection

        result = list_sources()

        assert result == ["modulo_1.pdf", "modulo_2.pdf"]

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_list_sources_empty_collection_returns_empty_list(
        self, mock_http: MagicMock
    ) -> None:
        """An empty (or nonexistent) collection returns an empty list, not an error."""
        from retrieval.vector_store import list_sources

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {"metadatas": []}
        mock_client.get_or_create_collection.return_value = mock_collection

        assert list_sources() == []

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_count_chunks_by_source_tallies_per_source(
        self, mock_http: MagicMock
    ) -> None:
        """count_chunks_by_source should tally chunks per source, ignoring bad metadata."""
        from retrieval.vector_store import count_chunks_by_source

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {
            "metadatas": [
                {"source": "modulo_1.pdf", "page": 1},
                {"source": "modulo_1.pdf", "page": 2},
                {"source": "modulo_2.pdf", "page": 1},
                {"page": 3},  # missing "source" — must be ignored
                None,  # defensive: Chroma can return None entries
            ]
        }
        mock_client.get_or_create_collection.return_value = mock_collection

        assert count_chunks_by_source() == {"modulo_1.pdf": 2, "modulo_2.pdf": 1}

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_count_chunks_by_source_empty_collection(
        self, mock_http: MagicMock
    ) -> None:
        """An empty collection yields an empty mapping, not an error."""
        from retrieval.vector_store import count_chunks_by_source

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {"metadatas": []}
        mock_client.get_or_create_collection.return_value = mock_collection

        assert count_chunks_by_source() == {}

    def test_delete_sources_empty_list_is_noop(self) -> None:
        """Deleting an empty source list must not even open a connection."""
        from retrieval.vector_store import delete_sources

        # No HttpClient patch on purpose: if this tried to connect, the test
        # would fail by attempting to reach a real server.
        assert delete_sources([]) == 0

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_delete_sources_removes_only_named_sources(
        self, mock_http: MagicMock
    ) -> None:
        """delete_sources deletes the ids of each named source and totals them."""
        from retrieval.vector_store import delete_sources

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.side_effect = [
            {"ids": ["a1", "a2"]},  # fixture_1.pdf
            {"ids": ["b1"]},  # fixture_2.pdf
        ]
        mock_client.get_or_create_collection.return_value = mock_collection

        deleted = delete_sources(["fixture_1.pdf", "fixture_2.pdf"])

        assert deleted == 3
        assert mock_collection.delete.call_count == 2
        # Only the ids belonging to the named sources are deleted — never a
        # blanket wipe of the collection.
        assert mock_collection.delete.call_args_list[0].kwargs["ids"] == ["a1", "a2"]
        assert mock_collection.delete.call_args_list[1].kwargs["ids"] == ["b1"]

    @patch("retrieval.vector_store.active_embedding_model_id")
    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_mismatch_detected_when_model_changed(
        self, mock_http: MagicMock, mock_model: MagicMock
    ) -> None:
        """Querying with a model other than the one that indexed must be caught.

        Vectors from two models are not comparable, and nothing raises: the
        search just returns unrelated passages. That is exactly how an
        English-only fallback silently degraded retrieval over a Spanish
        corpus, with no error anywhere.
        """
        from retrieval.vector_store import embedding_model_mismatch

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.metadata = {
            "embedding_model": "huggingface:sentence-transformers/all-MiniLM-L6-v2"
        }
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_model.return_value = (
            "huggingface:sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
        )

        mismatch = embedding_model_mismatch()

        assert mismatch is not None
        indexed_with, querying_with = mismatch
        assert "all-MiniLM-L6-v2" in indexed_with
        assert "multilingual" in querying_with

    @patch("retrieval.vector_store.active_embedding_model_id")
    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_no_mismatch_when_models_agree(
        self, mock_http: MagicMock, mock_model: MagicMock
    ) -> None:
        from retrieval.vector_store import embedding_model_mismatch

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.metadata = {"embedding_model": "gemini:models/gemini-embedding-001"}
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_model.return_value = "gemini:models/gemini-embedding-001"

        assert embedding_model_mismatch() is None

    @patch("retrieval.vector_store.active_embedding_model_id")
    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_collection_without_stamp_is_not_a_mismatch(
        self, mock_http: MagicMock, mock_model: MagicMock
    ) -> None:
        """Collections indexed before the stamp must not raise false alarms."""
        from retrieval.vector_store import embedding_model_mismatch

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.metadata = {}
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_model.return_value = "huggingface:whatever"

        assert embedding_model_mismatch() is None

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_reset_collection_drops_it_and_clears_the_cache(
        self, mock_http: MagicMock
    ) -> None:
        """--reset must delete the collection, not just overwrite chunks."""
        import retrieval.vector_store as vs

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        vs._collection = MagicMock()  # simula el wrapper cacheado

        vs.reset_collection()

        mock_client.delete_collection.assert_called_once()
        assert vs._collection is None

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_metadata_reads_are_paginated(self, mock_http: MagicMock) -> None:
        """Metadata scans must page, not pull the whole collection at once.

        An unbounded collection.get() over a growing collection is what
        caused a real ReadTimeout on GET /library/topics. This asserts each
        request is bounded and that a full page is followed by another
        request until a short page ends the scan.
        """
        from retrieval.vector_store import _METADATA_PAGE_SIZE, count_chunks_by_source

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        # First page full (triggers a second request), second page short.
        mock_collection.get.side_effect = [
            {"metadatas": [{"source": "a.pdf"}] * _METADATA_PAGE_SIZE},
            {"metadatas": [{"source": "b.pdf"}]},
        ]
        mock_client.get_or_create_collection.return_value = mock_collection

        counts = count_chunks_by_source()

        assert counts == {"a.pdf": _METADATA_PAGE_SIZE, "b.pdf": 1}
        assert mock_collection.get.call_count == 2
        first, second = mock_collection.get.call_args_list
        assert first.kwargs["limit"] == _METADATA_PAGE_SIZE
        assert first.kwargs["offset"] == 0
        assert second.kwargs["offset"] == _METADATA_PAGE_SIZE

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_delete_sources_reports_partial_deletion(
        self, mock_http: MagicMock
    ) -> None:
        """A mid-loop failure must surface how much was already deleted.

        Deletion is not atomic. Reporting a bare connection error would let
        the user believe the collection was untouched when it was not.
        """
        from retrieval.vector_store import PartialDeletionError, delete_sources

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.side_effect = [
            {"ids": ["a1", "a2"]},  # first source succeeds
            ValueError("chroma exploded"),  # second source fails
        ]
        mock_client.get_or_create_collection.return_value = mock_collection

        with pytest.raises(PartialDeletionError) as exc_info:
            delete_sources(["first.pdf", "second.pdf"])

        assert exc_info.value.deleted == 2
        assert exc_info.value.failed_sources == ["second.pdf"]

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_metadata_reads_raise_when_chromadb_is_unreachable(
        self, mock_http: MagicMock
    ) -> None:
        """An unreachable store must raise, never look like an empty one.

        Returning [] / {} / 0 here would be indistinguishable from "the
        collection is empty": GET /library/topics would answer ok=true with
        no topics, and --cleanup would report success after doing nothing.
        """
        from retrieval.vector_store import (
            count_chunks_by_source,
            delete_sources,
            list_sources,
        )

        mock_http.side_effect = ConnectionError("no server")

        for call in (
            list_sources,
            count_chunks_by_source,
            lambda: delete_sources(["fixture.pdf"]),
        ):
            with pytest.raises(ConnectionError):
                call()

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_delete_sources_skips_sources_with_no_chunks(
        self, mock_http: MagicMock
    ) -> None:
        """A source with nothing indexed is skipped without calling delete."""
        from retrieval.vector_store import delete_sources

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {"ids": []}
        mock_client.get_or_create_collection.return_value = mock_collection

        assert delete_sources(["never_ingested.pdf"]) == 0
        mock_collection.delete.assert_not_called()


# ──────────────────────────────────────────────────────────────────────
# Topic grouping (list_topics_grouped, _prettify_category, _category_key)
# ──────────────────────────────────────────────────────────────────────


class TestTopicGrouping:
    """Folder-based topic grouping used by ``GET /library/topics``.

    ``_prettify_category`` is a pure, domain-agnostic string
    transformation — tests here use synthetic folder names, never a
    hardcoded course-specific category, to keep the logic provably
    blind to the domain.
    """

    @pytest.fixture(autouse=True)
    def _reset_singletons(self) -> None:
        """Reset module-level client/collection singletons between tests."""
        import retrieval.vector_store as vs

        vs._client = None
        vs._collection = None

    @pytest.mark.parametrize(
        ("folder_name", "expected"),
        [
            ("03-bonos-hard-dollar", "Bonos Hard Dollar"),  # numeric prefix + dashes
            ("impuestos", "Impuestos"),  # no prefix, single word
            ("primeros_instrumentos", "Primeros Instrumentos"),  # underscores
            ("10-tips", "Tips"),  # two-digit prefix
        ],
    )
    def test_prettify_category(self, folder_name: str, expected: str) -> None:
        from retrieval.vector_store import _prettify_category

        assert _prettify_category(folder_name) == expected

    def test_category_key_uses_parent_folder(self) -> None:
        from retrieval.vector_store import _category_key

        assert (
            _category_key("03-bonos-hard-dollar/03-01 - Intro.pdf")
            == "03-bonos-hard-dollar"
        )

    def test_category_key_defaults_to_general_without_subfolder(self) -> None:
        """Sources ingested directly in the root fall into "General"."""
        from retrieval.vector_store import _category_key

        assert _category_key("sample-curso.pdf") == "General"

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_list_topics_grouped_mixed_sources(self, mock_http: MagicMock) -> None:
        """Sources with and without a subfolder group, order, and prettify correctly."""
        from retrieval.vector_store import list_topics_grouped

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {
            "metadatas": [
                {"source": "03-bonos-hard-dollar/03-02 - Medidas.pdf"},
                {"source": "03-bonos-hard-dollar/03-01 - Introducción.pdf"},
                {"source": "01-iniciacion-bolsa/01-01 - Guía.pdf"},
                {"source": "impuestos/08-01 - Glosario.pdf"},
                {"source": "sample-curso.pdf"},
            ]
        }
        mock_client.get_or_create_collection.return_value = mock_collection

        result = list_topics_grouped()

        assert result == [
            {"category": "Iniciacion Bolsa", "topics": ["01-01 - Guía"]},
            {
                "category": "Bonos Hard Dollar",
                "topics": ["03-01 - Introducción", "03-02 - Medidas"],
            },
            {"category": "Impuestos", "topics": ["08-01 - Glosario"]},
            {"category": "General", "topics": ["sample-curso"]},
        ]

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_list_topics_grouped_empty_collection_returns_empty_list(
        self, mock_http: MagicMock
    ) -> None:
        from retrieval.vector_store import list_topics_grouped

        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {"metadatas": []}
        mock_client.get_or_create_collection.return_value = mock_collection

        assert list_topics_grouped() == []


# ──────────────────────────────────────────────────────────────────────
# /library/topics endpoint tests
# ──────────────────────────────────────────────────────────────────────


class TestLibraryTopicsEndpoint:
    """FastAPI ``GET /library/topics`` contract.

    Confirms the grouped topic list is derived from the real
    ``list_topics_grouped`` helper (ChromaDB mocked) — never a hardcoded
    demo topic/category list.
    """

    @pytest.fixture(autouse=True)
    def _reset_singletons(self) -> None:
        """Reset module-level client/collection singletons between tests."""
        import retrieval.vector_store as vs

        vs._client = None
        vs._collection = None

    @pytest.fixture
    def client(self):
        """FastAPI TestClient wired to the real app."""
        from fastapi.testclient import TestClient
        from api.main import app
        return TestClient(app)

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_returns_topics_grouped_by_category(
        self, mock_http: MagicMock, client
    ) -> None:
        """Ingested sources come back grouped by folder, ordered, prettified."""
        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {
            "metadatas": [
                {"source": "03-bonos-hard-dollar/03-01 - Intro.pdf", "page": 1},
                {"source": "impuestos/08-01 - Glosario.pdf", "page": 1},
                {"source": "sample-curso.pdf", "page": 1},
            ]
        }
        mock_client.get_or_create_collection.return_value = mock_collection

        response = client.get("/library/topics")

        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["data"]["categories"] == [
            {"category": "Bonos Hard Dollar", "topics": ["03-01 - Intro"]},
            {"category": "Impuestos", "topics": ["08-01 - Glosario"]},
            {"category": "General", "topics": ["sample-curso"]},
        ]

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_returns_empty_list_when_nothing_ingested(
        self, mock_http: MagicMock, client
    ) -> None:
        """No ingested documents yields an empty categories list, not an error."""
        mock_client = MagicMock()
        mock_http.return_value = mock_client
        mock_collection = MagicMock()
        mock_collection.get.return_value = {"metadatas": []}
        mock_client.get_or_create_collection.return_value = mock_collection

        response = client.get("/library/topics")

        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["data"]["categories"] == []

    @patch("retrieval.vector_store.chromadb.HttpClient")
    def test_degrades_gracefully_when_chromadb_unreachable(
        self, mock_http: MagicMock, client
    ) -> None:
        """If ChromaDB is down, the endpoint reports ok=False, not a 500."""
        mock_http.side_effect = ConnectionError("chromadb offline")

        response = client.get("/library/topics")

        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is False
        assert body["data"]["categories"] == []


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
