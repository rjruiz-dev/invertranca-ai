# Design: InverTranca AI MVP

## 1. Technical Approach

InverTranca AI is a single-user, educational agentic assistant. The Chainlit UI sends messages to a FastAPI backend that runs a LangGraph agent. The agent routes intent, asks for missing data, calls tools, validates evidence, and returns cited answers. Reusable starting points: the StateGraph/persistence/audit pattern from `modular-rag-vectorial` and the in-process MCP server/RBAC pattern from `ciudad-analitica`.

## 2. Architecture Overview

```text
User (Chainlit)  →  FastAPI  →  LangGraph Agent  →  RAG (ChromaDB)
                            ↓
                      MCP Tools  →  yfinance / SQLite
                            ↓
                      LangSmith traces  +  local audit log
```

| Component | Responsibility | Interface |
|-----------|----------------|-----------|
| Chainlit UI | Chat, file upload, sidebar cards, quick actions | HTTP to FastAPI |
| FastAPI | `/chat`, `/health`, `/portfolio`, `/ticker`, `/alerts` | REST + JSON |
| LangGraph | Intent routing, follow-ups, tool orchestration, evidence gate | In-process graph invoke |
| RAG pipeline | PDF ingestion, embedding, retrieval, reranking | ChromaDB + Python API |
| MCP server | Financial tools with validation and demo RBAC | In-process function calls |
| SQLite | Portfolio, alerts, theses, price cache, audit log | SQLAlchemy / sqlite3 |
| LangSmith | Traces, latency, cost metadata | External API |

## 3. Architecture Decisions

| Decision | Choice | Alternatives | Rationale |
|----------|--------|--------------|-----------|
| UI framework | Chainlit | Angular, Streamlit, Gradio | Built-in chat, upload, sidebar; native LangGraph streaming; fits 30-day budget |
| Agent framework | LangGraph | Linear chain, custom state machine | Required cyclic behavior: retries, missing-data loops, evidence gate |
| MCP style | In-process Python server | Separate process / SSE | Simpler deployment; sufficient for single-user demo |
| Vector store | ChromaDB persistent | FAISS, Qdrant | Zero external dependency; easy Docker volume; good LangChain integration |
| Embeddings | Google `gemini-embedding-001` primary, HuggingFace fallback | OpenAI, local model | Aligns with Gemini LLM; free-tier friendly |
| Reranker | Cross-encoder `ms-marco-MiniLM-L-6-v2` | Cohere API, heuristic | Local, no quota, fast enough for course PDFs |
| Market data | yfinance for U.S. underlyings | Real-time Argentine APIs | Reliable free source; avoids regulatory/legal scope creep |
| Relational DB | SQLite | PostgreSQL | Portable, single-file, sufficient for demo |

## 4. Folder Structure

Follows the course deliverable structure. Module names inside packages use English identifiers; top-level folders keep the course Spanish names for evaluator alignment.

```text
invertranca-ai/
├── config/                      # Centralized env vars and thresholds
│   ├── settings.py
│   └── logging_config.py
├── retrieval/                   # PDF parsing, embedding, ChromaDB client
│   ├── ingest.py
│   ├── vector_store.py
│   └── embedder.py
├── ranking/                     # Cross-encoder reranker
│   └── reranker.py
├── orquestacion/                # LangChain chains and prompts
│   ├── chains.py
│   └── prompts.py
├── agente/                      # LangGraph state, nodes, graph builder
│   ├── state.py
│   ├── nodes.py
│   ├── graph_builder.py
│   └── persistence.py
├── adaptadores_mcp/             # MCP server, tools, security
│   ├── mcp_server.py
│   ├── security.py
│   └── tools/
│       ├── quotes.py
│       ├── indicators.py
│       ├── portfolio.py
│       ├── alerts.py
│       └── thesis.py
├── observabilidad/              # LangSmith config, metrics, audit
│   ├── langsmith_config.py
│   ├── metrics.py
│   └── audit.py
├── despliegue/                  # Docker and Kubernetes
│   ├── docker/
│   │   ├── Dockerfile.api
│   │   ├── Dockerfile.ui
│   │   └── docker-compose.yml
│   └── kubernetes/
│       ├── namespace.yaml
│       ├── configmap.yaml
│       ├── deployment.yaml
│       └── service.yaml
├── api/                         # FastAPI entrypoints
│   └── main.py
├── ui/                          # Chainlit entrypoint
│   └── app.py
├── tests/
├── docs/
└── data/                        # Sample docs and seed DB
```

## 5. LangGraph Agent Design

### State Schema

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    intent: str | None                     # educative | portfolio | ticker | alert | thesis | comparison | out_of_scope
    intent_confidence: float
    extracted_entities: dict               # {ticker, timeframe, target, condition, ...}
    missing_fields: list[str]
    portfolio_id: int | None
    retrieved_docs: list[Document]
    tool_calls: list[dict]
    tool_results: list[dict]
    draft_answer: str
    final_answer: str
    evidence_passed: bool
    retry_count: int                       # 0..2
    run_id: str
```

### Nodes and Edges

```text
START → router
router → ask_missing  (if missing fields)
ask_missing → END
router → retrieve     (educative/comparison)
router → tool_executor (portfolio/ticker/alert/thesis)
retrieve → generate
tool_executor → generate
generate → evidence_gate
evidence_gate → respond  (if passed)
evidence_gate → generate (if retry_count < 2)
evidence_gate → respond  (fallback "no evidence" if retries exhausted)
respond → END
```

- **Intent router**: lightweight LLM call with constrained output, confidence threshold 0.7; low confidence routes to `ask_missing`.
- **Missing-data follow-up**: one field at a time; asks ticker first, then timeframe/condition.
- **Retry logic**: any tool failure increments `retry_count`; graph falls back after 2 retries.
- **Evidence gate**: regex/parser checks for `[source: ..., page N]` citations or explicit "sin evidencia"; otherwise triggers regeneration.

## 6. MCP Server Design

All tools return `{ok: bool, data: Any, error: str|None, meta: dict}`.

| Tool | Parameters | Returns | Purpose |
|------|------------|---------|---------|
| `get_quote` | `ticker: str`, `user_id: str` | price, currency, last_update | Cached U.S. underlying quote |
| `calculate_indicators` | `ticker: str`, `timeframe: str` | EMAs, RSI, MACD, ATR, volume | Technical indicator payload |
| `get_portfolio` | `user_id: str` | positions list | Raw portfolio rows |
| `calculate_portfolio_allocation` | `user_id: str` | percentages by ticker/asset class | Allocation summary |
| `analyze_concentration` | `user_id: str`, `threshold: float=0.20` | top-5, flags | Concentration risk |
| `create_alert` | `ticker`, `condition` (">" / "<"), `target`, `user_id` | alert id | Persist price alert |
| `evaluate_alerts` | `user_id: str` | triggered list | On-demand alert check |
| `create_thesis` | `ticker`, `prediction`, `target_price`, `rationale`, `user_id` | thesis id | Persist open thesis |
| `close_thesis` | `thesis_id`, `actual_price`, `user_id` | outcome comparison | Close and compare |
| `list_theses` | `user_id`, `status` | thesis list | Open/closed theses |
| `compare_instruments` | `ticker_a`, `ticker_b`, `user_id` | side-by-side data | Instrument comparison |

### Security

- `user_id` must equal `"demo"`; otherwise return `403 unauthorized`.
- Input validation via Pydantic models on every tool.
- Allowed tickers whitelist for CEDEAR analysis.
- No raw SQL strings built from LLM arguments; use parameterized queries.

## 7. RAG Pipeline Design

1. **PDF ingestion**: `PyPDFLoader` extracts text per page; metadata includes `source` filename and `page`.
2. **Chunking**: `RecursiveCharacterTextSplitter` with separators `["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""]`, `chunk_size=MAX_CHUNK_TOKENS` (default 512), `chunk_overlap=CHUNK_OVERLAP` (default 100).
3. **Embedding**: primary `GoogleGenerativeAIEmbeddings(model="models/gemini-embedding-001")`; fallback `HuggingFaceEmbeddings("sentence-transformers/all-MiniLM-L6-v2")`.
4. **Vector store**: ChromaDB collection `invertranca_course`, persistent at `./data/chroma_db`.
5. **Retrieval**: initial `k=RETRIEVAL_K` (default 10).
6. **Reranking**: cross-encoder `ms-marco-MiniLM-L-6-v2`; top `RERANK_TOP_K=3` kept.
7. **Citations**: prompt template requires every claim to cite `[source: {source}, page {page}]`; evidence gate validates presence.

## 8. Data Models

### SQLite Schema

```sql
CREATE TABLE brokers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE instrumentos (
    id INTEGER PRIMARY KEY,
    ticker TEXT UNIQUE NOT NULL,
    nombre TEXT,
    asset_class TEXT,        -- equity | bond | fci | cedear | caucion | other
    is_supported BOOLEAN DEFAULT 1
);

CREATE TABLE operaciones (
    id INTEGER PRIMARY KEY,
    broker_id INTEGER,
    fecha_liquidacion TEXT,
    comprobante_tipo TEXT,
    numero_comprobante TEXT,
    ticker TEXT,
    cantidad DECIMAL,
    precio DECIMAL,
    monto DECIMAL,
    moneda TEXT,
    FOREIGN KEY (broker_id) REFERENCES brokers(id)
);

CREATE TABLE alerts (
    id INTEGER PRIMARY KEY,
    user_id TEXT,
    ticker TEXT,
    condition TEXT CHECK(condition IN ('>', '<')),
    target DECIMAL,
    status TEXT CHECK(status IN ('active','triggered','closed')),
    created_at TEXT,
    triggered_at TEXT
);

CREATE TABLE theses (
    id INTEGER PRIMARY KEY,
    user_id TEXT,
    ticker TEXT,
    prediction TEXT CHECK(prediction IN ('bullish','bearish','neutral')),
    target_price DECIMAL,
    rationale TEXT,
    status TEXT CHECK(status IN ('open','closed')),
    created_at TEXT,
    closed_at TEXT,
    actual_price DECIMAL
);

CREATE TABLE price_cache (
    ticker TEXT PRIMARY KEY,
    price DECIMAL,
    currency TEXT,
    last_update TEXT,
    ttl_seconds INTEGER
);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    run_id TEXT,
    node TEXT,
    intent TEXT,
    timestamp TEXT,
    snapshot_keys TEXT
);
```

### ChromaDB Collection

- Collection name: `invertranca_course`
- Document metadata: `{source, page, chunk_index, text}`
- Distance function: cosine

## 9. UI/UX Design

Chainlit is the frontend. The UI is chat-first; every flow starts as a message.

### Welcome screen

```text
┌─────────────────────────────────────────┐
│  Hola, soy InverTranca AI.              │
│  Preguntame sobre el curso, analizá     │
│  un ticker o subí tu portfolio.         │
│                                         │
│  [¿Qué es una caución?]                 │
│  [Analizá META]  [Subir portfolio]      │
│  [Nueva alerta]  [Mis tesis]            │
└─────────────────────────────────────────┘
```

### Sidebar tabs

- **Portfolio**: upload button, positions table, concentration card, omitted count.
- **Alerts**: active alerts list with ticker, condition, target, creation date.
- **Sources**: indexed PDFs, chunk count, last ingestion date.
- **Thesis**: open theses with prediction and target.

### Assistant message cards

- Scenario output: three sections `Alcista / Base / Bajista` with levels and invalidation.
- Portfolio output: allocation table + concentration warning card.
- Citations: small badges below answer: `📄 Introducción a cauciones.pdf · p. 12`.

## 10. Observability Design

- **LangSmith**: project name `invertranca-ai`; trace every graph invoke, tool call, and retrieval; metadata includes `run_id`, `intent`, `model`, `retry_count`.
- **Local audit log**: JSON Lines at `storage/audit.jsonl`, rotated at `AUDIT_LOG_MAX_BYTES` with `AUDIT_LOG_BACKUP_COUNT` backups. Each line: `{run_id, timestamp, node, intent, snapshot_keys}`.
- **Metrics**: `latency_ms`, `error_count`, `hallucination_flag_count`, `retrieval_score_avg`, `cost_per_run_usd`.
- **Health endpoint**: `GET /health` returns `{"status":"ok"}` only if SQLite and ChromaDB are reachable.

## 11. Deployment Design

### Docker Compose services

| Service | Image | Purpose |
|---------|-------|---------|
| `api` | `Dockerfile.api` | FastAPI + agent + MCP |
| `ui` | `Dockerfile.ui` | Chainlit frontend |
| `chromadb` | `chromadb/chroma` | Vector database |

`docker-compose.yml` mounts `./data` for SQLite and Chroma persistence, reads `.env`, uses `depends_on` with health checks.

### Kubernetes manifests

- `namespace.yaml`: `invertranca-ai`
- `configmap.yaml`: non-secret env vars
- `deployment.yaml`: FastAPI + Chainlit containers
- `service.yaml`: ClusterIP on port 8000

Secrets are documented as manually created; TLS/ingress are out of scope.

## 12. Token Control Design

Centralized in `config/settings.py` and enforced at the boundaries.

| Variable | Default | Enforced At |
|----------|---------|-------------|
| `MAX_RESPONSE_TOKENS` | 512 | LLM invocation |
| `MAX_HISTORY_MESSAGES` | 6 | Prompt builder |
| `MAX_CHUNK_TOKENS` | 512 | Text splitter |
| `CHUNK_OVERLAP` | 100 | Text splitter |
| `RETRIEVAL_K` | 10 | Vector search |
| `RERANK_TOP_K` | 3 | Reranker output |
| `MAX_CONTEXT_TOKENS` | 1500 | Prompt builder; triggers summarization |
| `MAX_TOOL_OUTPUT_TOKENS` | 500 | Tool result summarizer |
| `MAX_PORTFOLIO_SUMMARY_TOKENS` | 400 | Portfolio report generator |
| `MAX_INDICATOR_TOKENS` | 400 | Indicator payload formatter |
| `MAX_ALERT_SUMMARY_TOKENS` | 200 | Alert evaluation formatter |
| `MAX_THESIS_SUMMARY_TOKENS` | 200 | Thesis list formatter |
| `MAX_RATIONALE_TOKENS` | 200 | Thesis rationale truncation |

## 13. Risk Mitigations Mapped to Design

| Risk | Design Mitigation |
|------|-------------------|
| PDF chunking quality | Recursive splitter with heading-aware separators; configurable chunk size; overlap; spot-check with 5 real queries |
| Financial hallucinations | Evidence gate; citation rule in prompt; "sin evidencia" fallback; scenario labels as hypotheses |
| yfinance rate limits | SQLite price cache with TTL; on-demand alert evaluation; graceful fallback to stale data |
| LLM quota/cost | HuggingFace fallback model; token caps; history cap; shorter response guidance |
| Portfolio Excel format drift | Schema validator with explicit missing-column error; CSV fallback |
| Tool misuse | Pydantic validation; `user_id="demo"` RBAC; ticker whitelist; parameterized SQL |
| Scope creep | Out-of-scope intent routed to refusal message; no order execution or real-time Argentine feeds |

## 14. Implementation Phases / Work Units

30-day ordered slices, each ending with a runnable checkpoint.

| Phase | Days | Work Unit | Deliverable |
|-------|------|-----------|-------------|
| 1 | 1–4 | Project scaffold + config + SQLite schema | `docker compose build`, `/health` ok |
| 2 | 5–8 | RAG pipeline: ingestion, embedding, retrieval, reranking | Query "caución" returns cited chunks |
| 3 | 9–12 | MCP tools: quotes, indicators, portfolio, alerts, thesis | All tools callable and validated |
| 4 | 13–16 | Portfolio analysis: upload, allocation, concentration | Bullmarket Excel parses; omitted count shown |
| 5 | 17–20 | LangGraph agent: router, follow-ups, tool loop, evidence gate | End-to-end chat flows for all intents |
| 6 | 21–24 | Technical scenarios + Chainlit UI | META scenarios render; sidebar tabs work |
| 7 | 25–27 | Observability: LangSmith, audit log, metrics | Every run traced; audit log rotates |
| 8 | 28–30 | Deployment hardening, docs, demo | `docker compose up`, K8s manifests, README |

## 15. Testing Strategy

| Layer | What to Test | Approach |
|-------|--------------|----------|
| Unit | Settings validation, chunking, tool input validators, Pydantic schemas | pytest with fixtures |
| Integration | FastAPI endpoints, RAG retrieve→rerank→cite, MCP tool chain | `TestClient` + temporary ChromaDB/SQLite |
| E2E | Chainlit smoke flows | Manual for MVP; document expected interactions |

## 16. Migration / Rollout

No data migration is required. SQLite schema is created on first startup. PDF ingestion is a manual one-time step via a CLI script or API call. Rollback: `docker compose down -v` or delete `openspec/changes/invertranca-ai/` and restart from exploration.

## 17. Open Questions

- [ ] Confirm the exact course PDF heading structure to tune chunk separators.
- [ ] Decide final embedding model: Gemini primary + HF fallback, or HF only to avoid quota coupling.
- [ ] Map CEDEAR tickers to yfinance underlying symbols (e.g., GGAL → ?).
- [ ] Choose LangGraph checkpoint persistence: SQLite custom or LangGraph in-memory for MVP.
