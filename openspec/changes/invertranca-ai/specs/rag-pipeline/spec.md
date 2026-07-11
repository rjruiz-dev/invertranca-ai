# RAG Pipeline Specification

## Purpose

Ingest private investment course PDFs, chunk them, embed them in ChromaDB, retrieve relevant chunks, re-rank candidates, and cite sources in every generated answer.

## Requirements

### Requirement: PDF Ingestion

The system MUST accept one or more PDF files and extract text with page-level metadata.

#### Scenario: Ingest course PDFs

- GIVEN a directory containing course PDFs
- WHEN the ingestion job runs
- THEN each PDF is parsed into text blocks with `source` and `page` metadata
- AND the system reports total pages and documents processed

#### Scenario: Duplicate ingestion is idempotent

- GIVEN a PDF already indexed in ChromaDB
- WHEN ingestion runs again with the same file
- THEN existing chunks for that file are replaced, not duplicated

### Requirement: Chunking

The system MUST split documents into semantically useful chunks using a recursive character splitter.

#### Scenario: Chunk size respects token budget

- GIVEN a long PDF page
- WHEN the splitter runs
- THEN no chunk exceeds `MAX_CHUNK_TOKENS` (env-configurable, default 512)
- AND chunk overlap is configurable via `CHUNK_OVERLAP`

#### Scenario: Preserve section boundaries

- GIVEN a PDF with clear headings
- WHEN chunks are created
- THEN the splitter SHOULD prefer breaks at paragraph or heading boundaries

### Requirement: Embedding and Vector Storage

The system MUST generate embeddings and store them in ChromaDB with retrievable metadata.

#### Scenario: Index chunks

- GIVEN parsed chunks
- WHEN embeddings are computed
- THEN each chunk is stored with `source`, `page`, and `text` metadata
- AND the collection name is configurable via `CHROMA_COLLECTION`

### Requirement: Semantic Retrieval

The system MUST retrieve the top-K candidate chunks for a user query.

#### Scenario: Query about caución

- GIVEN the query "¿Qué es una caución?"
- WHEN retrieval runs
- THEN at least one chunk about cauciones is returned with source and page

### Requirement: Re-ranking

The system MUST re-rank retrieval candidates with a cross-encoder before sending them to the LLM.

#### Scenario: Re-rank improves relevance

- GIVEN 10 candidate chunks
- WHEN the cross-encoder re-ranks them
- THEN the top `RERANK_TOP_K` chunks (env-configurable, default 3) are returned in relevance order

### Requirement: Source Citations

The system MUST include citations for every factual claim derived from PDFs.

#### Scenario: Answer cites sources

- GIVEN a generated answer uses retrieved chunks
- WHEN the response is returned
- THEN each claim is accompanied by `[source: file.pdf, page N]` references
- AND claims without evidence are labelled "sin evidencia en el material del curso"

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| PDF chunking quality | Recursive splitter with heading-aware breaks; overlap; configurable chunk size; manual spot-check with 5 course queries |
| Retrieval misses | Log retrieval scores; fallback to broader K if top reranked score is below threshold |
| Source hallucinations | Citation rule enforced in prompt; evidence validator in cyclic agent |

## Token Control

- `MAX_CHUNK_TOKENS` caps chunk length.
- `RERANK_TOP_K` limits context chunks sent to LLM.
- Retrieved context is summarized if total tokens exceed `MAX_CONTEXT_TOKENS`.

## Out of Scope

- Web scraping or external document ingestion.
- Automatic chunk-size tuning.
- OCR for scanned PDFs (assume text-based PDFs for MVP).

## Dependencies

- `cyclic-agent` for evidence validation and citation enforcement.
- `observability` for logging retrieval scores and traces.
