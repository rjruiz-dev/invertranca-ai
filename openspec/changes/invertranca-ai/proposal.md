# Proposal: InverTranca AI MVP

## Intent

30-day educational agentic assistant for Argentine retail investors. Answers investment questions from private course PDFs, analyzes Bullmarket Excel portfolios, generates CEDEAR technical scenarios, tracks theses/alerts. No order execution or financial advice. Covers all 7 required AI Engineering layers.

## Scope

### In Scope
- PDF ingestion + ChromaDB search + cross-encoder re-ranking + source citations
- LangGraph cyclic agent: intent routing, missing-data follow-ups, tool orchestration, evidence validation, 2-retry cap
- MCP server: 7+ tools (quote, indicators, portfolio, concentration, alerts, thesis, comparison)
- Portfolio upload (Bullmarket Excel/CSV): allocation, concentration; omit unsupported instruments silently
- CEDEAR analysis (EMA/RSI/MACD/ATR) + bullish/base/bearish scenarios; draft-mode pre-PDF ingestion
- Price alerts: create, store, on-demand eval + passive sidebar
- Investment thesis: create, close, compare predicted vs actual
- Chainlit UI + FastAPI + Docker compose + K8s + LangSmith
- Token control: summarization, chunk limits, history cap, cheaper model

### Out of Scope
Order execution, Argentine real-time prices, multi-user auth, Angular/React, production secrets, news APIs, Arize, YouTube video, alert scheduler, backtesting, LLM-as-Judge.

## Capabilities

### New Capabilities
- `rag-pipeline`: PDF ingest, vector search, rerank, cite
- `cyclic-agent`: intent routing, missing-data follow-up, tool orchestration, evidence gate
- `mcp-financial-tools`: quote, indicators, portfolio, concentration, alerts, thesis, comparison
- `portfolio-analysis`: upload, allocation, concentration, unsupported instrument omission
- `technical-scenarios`: CEDEAR indicators + scenarios, built-in methodology fallback
- `price-alerts`: create, store, on-demand eval, sidebar display
- `investment-thesis`: create, close, outcome comparison
- `observability`: LangSmith traces + local audit log
- `deployment`: docker compose + K8s manifests

### Modified Capabilities
None.

## Approach

Hybrid from three demos: LangGraph + persistence (`modular-rag-vectorial`), MCP server (`ciudad-analitica`), CrossEncoder reranking (`VECTORIAL_PDFS`). FastAPI hosts agent; Chainlit provides UI. SQLite, ChromaDB. yfinance for U.S. underlyings; static CSVs for Argentine data.

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| LLM quota (Gemini free tier) | Medium | Hugging Face fallback |
| yfinance rate limits | Medium | SQLite cache |
| PDF chunking quality | High | RecursiveCharacterTextSplitter + reranker |
| Financial hallucinations | High | Evidence validator; "no evidence" gate |
| Scope creep | High | Out-of-scope list enforced every phase |

## Rollback Plan

Delete `openspec/changes/invertranca-ai/` and restart from exploration.

## Dependencies

Gemini API key (or Hugging Face token), LangSmith API key, yfinance (rate-limited), course PDFs (user-provided).

## Success Criteria

- [ ] "¿Qué es una caución?" → PDF citations
- [ ] Upload Bullmarket Excel → concentration + omitted count
- [ ] "Analizá META en diario" → scenarios + draft label
- [ ] Create alert → "revisá mis alertas" evaluates all
- [ ] Create thesis → close → outcome comparison
- [ ] `docker compose up` + LangSmith trace
