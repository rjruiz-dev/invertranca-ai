# Tasks: InverTranca AI MVP

> 📅 **Target delivery date: 30/07** (hard deadline 08/08). Day 1 in this plan is 10/07. The schedule compresses the original 30-day plan into ~21 days without removing functionality.

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | 3,500–4,500 |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | 8 stacked PRs by layer |
| Delivery strategy | ask-on-risk |
| Chain strategy | stacked-to-main |

Decision needed before apply: Yes
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | PR | Depends |
|------|------|----|---------|
| 1 | Scaffold, config, SQLite schema, base API | PR 1 | — |
| 2a | RAG Core: ingestion, embedding, vector store, reranker | PR 2a | PR 1 |
| 2b | RAG CLI, tests, fixtures, docs | PR 2b | PR 2a |
| 3a | MCP Core: server, security, quotes, indicators | PR 3a | PR 1 |
| 3b | MCP Portfolio: portfolio, alerts, thesis, comparison | PR 3b | PR 3a |
| 4 | Portfolio upload, allocation, concentration | PR 4 | PR 1, PR 3a |
| 5 | LangGraph router, follow-ups, evidence gate | PR 5 | PR 2b, PR 3b |
| 6a | LLM integration + technical scenarios | PR 6a | PR 3b, PR 5 |
| 6b | Chainlit UI + Docker Compose UI service | PR 6b | PR 6a |
| 7 | LangSmith traces, audit log, metrics, health | PR 7 | prior |
| 8 | Docker Compose, K8s manifests, docs | PR 8 | PR 7 |

## Phase 1: Foundation (Days 1–2)

- [x] 1.1 Add `pyproject.toml` with FastAPI, LangGraph, Chainlit, ChromaDB, yfinance.
- [x] 1.2 Create `config/settings.py` and `config/logging_config.py` with token caps.
- [x] 1.3 Add `.env.example` and SQLite schema in `data/schema.sql`.
- [x] 1.4 Create `api/db.py` and stub `api/main.py` with `/health`.

## Phase 2: RAG Pipeline (Days 3–5)

- [x] 2.1 Implement `retrieval/ingest.py` to parse PDFs with source/page metadata.
- [x] 2.2 Implement `retrieval/embedder.py` with Gemini primary and HuggingFace fallback.
- [x] 2.3 Implement `retrieval/vector_store.py` and `ranking/reranker.py`.
- [x] 2.4 Add `scripts/ingest_pdfs.py` and verify caución retrieval scenario.

## Phase 3a: MCP Core Tools (Days 6–7)

- [x] 3a.1 Create `adaptadores_mcp/mcp_server.py` and `adaptadores_mcp/security.py`.
- [x] 3a.2 Implement `tools/quotes.py` with SQLite cache and `tools/indicators.py`.
- [x] 3a.3 Add Pydantic validators and unit tests for quotes and indicators.

## Phase 3b: MCP Portfolio Tools (Day 8)

- [x] 3b.1 Implement `tools/portfolio.py`, `tools/alerts.py`, `tools/thesis.py`, `tools/comparison.py`.
- [x] 3b.2 Add unit tests for portfolio, alerts, thesis, and comparison tools.

## Phase 4: Portfolio Analysis (Days 9–11)

- [x] 4.1 Add portfolio upload endpoint and `portfolio/parser.py` for Excel/CSV.
- [x] 4.2 Build schema validator and map rows to `operaciones` with `Decimal`.
- [x] 4.3 Implement allocation by ticker and asset class.
- [x] 4.4 Implement concentration analysis and test with Bullmarket Excel.

## Phase 5: Cyclic Agent (Days 12–14)

- [x] 5.1 Define `agente/state.py` TypedDict and `agente/nodes.py` core nodes.
- [x] 5.2 Build `agente/graph_builder.py` with retry cap of 2.
- [x] 5.3 Add `agente/persistence.py` and wire `/chat` endpoint.
- [x] 5.4 Test end-to-end flows for all intents.

## Phase 6a: LLM Integration + Technical Scenarios (Days 15–16)

- [x] 6.1 Add CEDEAR whitelist and yfinance mapping.
- [x] 6.2 Build bullish/base/bearish scenario generator with draft label.
- [x] 6a.3 Integrate LLM via OpenCode Go (OpenAI-compatible) into agente/nodes.py.
- [x] 6a.4 Add LLM settings to config/settings.py and .env.example.
- [x] 6a.5 Add openai dependency to pyproject.toml.

## Phase 6b: Chainlit UI + Docker (Day 17)

- [x] 6.3 Create Chainlit `ui/app.py` with sidebar tabs and quick actions.
- [x] 6.4 Verify META scenario flow and sidebar rendering.
- [x] 6b.3 Add .chainlit/config.toml and ui service to docker-compose.yml.

## Phase 7: Observability (Days 18–19)

- [ ] 7.1 Configure LangSmith tracing in `observabilidad/langsmith_config.py`.
- [ ] 7.2 Implement `observabilidad/audit.py` with JSON Lines rotation.
- [ ] 7.3 Add metrics and complete `/health` with SQLite/Chroma checks.
- [ ] 7.4 Test audit log contains expected node transitions.

## Phase 8: Deployment + Docs (Days 20–21)

- [ ] 8.1 Create `despliegue/docker/Dockerfile.api` and `Dockerfile.ui`.
- [ ] 8.2 Add `despliegue/docker/docker-compose.yml` with health checks.
- [ ] 8.3 Add K8s manifests: namespace, configmap, deployment, service.
- [ ] 8.4 Write deployment README and run `docker compose up` verification.
