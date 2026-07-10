"""RAG pipeline — PDF ingestion, embedding, vector storage. (Phase 2)"""

from retrieval.embedder import get_embedder
from retrieval.ingest import load_pdfs, split_documents
from retrieval.vector_store import add_documents, get_collection, search

__all__ = [
    "add_documents",
    "get_collection",
    "get_embedder",
    "load_pdfs",
    "search",
    "split_documents",
]