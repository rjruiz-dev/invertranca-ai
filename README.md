# InverTranca AI

AI-powered financial analysis and education assistant for Argentine retail investors.

## Quick Start (Phase 1 — Foundation)

### Prerequisites

- Docker and Docker Compose

### Setup

1. **Clone the repo**

   ```bash
   git clone <repo-url> && cd invertranca-ai
   ```

2. **Create your `.env` file**

   ```bash
   cp .env.example .env
   # Edit .env with your Gemini API key if you have one.
   # Phase 1 works without any API key — only /health requires no LLM.
   ```

3. **Start the services**

   ```bash
   docker compose up -d
   ```

4. **Verify**

   ```bash
   curl http://localhost:8000/health
   # → {"status":"ok"}
   ```

### What Phase 1 Delivers

| Component | Status |
|-----------|--------|
| FastAPI app with `/health` | ✅ |
| SQLite schema (7 tables) — auto-created on startup | ✅ |
| ChromaDB service (ready for Phase 2) | ✅ |
| Centralised settings with token caps | ✅ |
| Folder structure for all 8 phases | ✅ |

### Architecture

```
User (Chainlit) → FastAPI → LangGraph Agent → RAG (ChromaDB)
                            ↓
                      MCP Tools → yfinance / SQLite
                            ↓
                      LangSmith traces + local audit log
```

### Project Structure

```
invertranca-ai/
├── api/                # FastAPI entrypoints
├── config/             # Centralised settings and logging
├── retrieval/          # PDF ingestion and embedding (Phase 2)
├── ranking/            # Cross-encoder reranker (Phase 2)
├── orquestacion/       # LangChain chains and prompts
├── agente/             # LangGraph agent (Phase 5)
├── adaptadores_mcp/    # MCP financial tools (Phase 3)
├── observabilidad/     # LangSmith, metrics, audit (Phase 7)
├── despliegue/         # Dockerfiles and K8s manifests (Phase 8)
├── ui/                 # Chainlit frontend (Phase 6)
├── data/               # SQLite DB and Chroma vector store
├── tests/              # Test suite
└── scripts/            # CLI utilities (PDF ingest, etc.)
```

### Next Phases

| PR | Phase | What |
|----|-------|------|
| PR 2 | RAG Pipeline | PDF ingest, embedding, retrieval, reranking |
| PR 3 | MCP Tools | Quotes, indicators, portfolio, alerts, thesis |
| PR 4 | Portfolio Analysis | Upload, allocation, concentration |
| PR 5 | Cyclic Agent | LangGraph router, follow-ups, evidence gate |
| PR 6 | Scenarios + UI | Technical scenarios, Chainlit frontend |
| PR 7 | Observability | LangSmith traces, audit log, metrics |
| PR 8 | Deployment | Docker hardening, K8s manifests, docs |
