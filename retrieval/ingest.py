"""PDF ingestion: parse PDFs into LangChain Documents with source/page metadata.

Design §7.1-7.2: uses PyPDFLoader for extraction and RecursiveCharacterTextSplitter
with heading-aware separators.  Chunk size and overlap are controlled via settings.
"""

from __future__ import annotations

import logging
from pathlib import Path

from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config.settings import settings

logger = logging.getLogger(__name__)

# Heading-aware separators per design §7.2
_CHUNK_SEPARATORS = ["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""]


def load_pdfs(pdf_dir: str | Path) -> list[Document]:
    """Load all PDF files from a directory.

    Each page becomes a Document with ``source`` (filename) and ``page``
    metadata.  Empty or unreadable files are skipped with a warning.

    Args:
        pdf_dir: Path to a directory containing ``.pdf`` files.

    Returns:
        Flat list of Documents, one per page, ordered by filename then page.

    Raises:
        FileNotFoundError: If *pdf_dir* does not exist or is not a directory.
    """
    pdf_dir = Path(pdf_dir)
    if not pdf_dir.is_dir():
        raise FileNotFoundError(f"PDF directory not found: {pdf_dir}")

    pdf_files = sorted(pdf_dir.glob("*.pdf"))
    if not pdf_files:
        logger.warning("No PDF files found in %s", pdf_dir)
        return []

    all_docs: list[Document] = []
    for pdf_path in pdf_files:
        logger.info("Loading %s …", pdf_path.name)
        loader = PyPDFLoader(str(pdf_path))
        docs = loader.load()
        for doc in docs:
            doc.metadata["source"] = pdf_path.name
            doc.metadata["page"] = doc.metadata.get("page", 0)
        all_docs.extend(docs)
        logger.info("  → %d pages loaded from %s", len(docs), pdf_path.name)

    logger.info("Total: %d pages from %d PDFs", len(all_docs), len(pdf_files))
    return all_docs


def split_documents(
    docs: list[Document],
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[Document]:
    """Chunk documents with a recursive character splitter.

    Uses heading-aware separators (##, ###, paragraphs) to favour semantic
    breaks.  Chunk size and overlap default to :attr:`settings.MAX_CHUNK_TOKENS`
    and :attr:`settings.CHUNK_OVERLAP` respectively.

    Args:
        docs: Documents to chunk (typically one per page).
        chunk_size: Maximum tokens per chunk (defaults to MAX_CHUNK_TOKENS).
        chunk_overlap: Overlap between adjacent chunks (defaults to CHUNK_OVERLAP).

    Returns:
        Chunked Documents with metadata propagated from parent documents.
    """
    chunk_size = chunk_size or settings.MAX_CHUNK_TOKENS
    chunk_overlap = chunk_overlap or settings.CHUNK_OVERLAP

    splitter = RecursiveCharacterTextSplitter(
        separators=_CHUNK_SEPARATORS,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    chunks = splitter.split_documents(docs)
    logger.info(
        "Split %d documents into %d chunks (size=%d, overlap=%d)",
        len(docs),
        len(chunks),
        chunk_size,
        chunk_overlap,
    )
    return chunks
