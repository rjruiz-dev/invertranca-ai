# Archive Report — InverTranca AI MVP

**Change**: invertranca-ai
**Archived at**: 2026-07-11
**Archive path**: `openspec/changes/archive/2026-07-11-invertranca-ai/`
**Mode**: hybrid (OpenSpec + Engram)

## Task Completion Gate

All 39 tasks across 8 phases are checked complete (`[x]`). No unchecked implementation tasks remain.

| Phase | Tasks | Status |
|-------|-------|--------|
| Phase 1: Foundation | 1.1–1.4 | ✅ All complete |
| Phase 2: RAG Pipeline | 2.1–2.4 | ✅ All complete |
| Phase 3a: MCP Core Tools | 3a.1–3a.3 | ✅ All complete |
| Phase 3b: MCP Portfolio Tools | 3b.1–3b.2 | ✅ All complete |
| Phase 4: Portfolio Analysis | 4.1–4.4 | ✅ All complete |
| Phase 5: Cyclic Agent | 5.1–5.4 | ✅ All complete |
| Phase 6a: LLM + Scenarios | 6.1–6.2, 6a.3–6a.5 | ✅ All complete |
| Phase 6b: Chainlit UI + Docker | 6.3–6.4, 6b.3 | ✅ All complete |
| Phase 7: Observability | 7.1–7.4 | ✅ All complete |
| Phase 8: Deployment + Docs | 8.1–8.4 | ✅ All complete |

## Verification Report Summary

**Verdict**: PASS — READY FOR ARCHIVE
- **Tests**: 277 passed, 0 failed, 1 skipped (Gemini API key), 18.40s
- **Spec compliance**: 50/52 scenarios compliant, 0 failing, 2 partial
- **Issues**: 0 CRITICAL, 3 WARNINGs (all resolved prior to archive)
- **Build**: Docker Compose YAML validated (3 services: api, ui, chromadb)
- **Coverage**: Not measured (no `--cov` threshold configured)

## Specs Synced

9 delta specs copied from change folder to `openspec/specs/{domain}/spec.md` (no existing main specs to merge — full spec copy):

| Domain | Action | Details |
|--------|--------|---------|
| rag-pipeline | Created | 7 requirements: PDF Ingestion, Chunking, Embedding, Retrieval, Re-ranking, Citations |
| cyclic-agent | Created | 7 requirements: Intent Routing, Missing-Data, Tool Orchestration, Evidence Gate, Retry Cap, History Cap |
| mcp-financial-tools | Created | 9 requirements: Tool Registry, Validation, Quote, Indicator, Portfolio, Alert, Thesis, Comparison, RBAC |
| portfolio-analysis | Created | 7 requirements: File Upload, Schema Validation, Normalization, Unsupported Omission, Allocation, Concentration |
| technical-scenarios | Created | 5 requirements: Supported Universe, Indicators, Scenario Generation, Methodology Fallback, PDF Integration |
| price-alerts | Created | 5 requirements: Alert Creation, Storage, On-Demand Eval, Triggered Handling, Sidebar Display |
| investment-thesis | Created | 5 requirements: Thesis Creation, Storage, Closure, Outcome Comparison, List Open |
| observability | Created | 5 requirements: LangSmith Tracing, Audit Log, Metrics, Cost Tracking, Health Endpoint |
| deployment | Created | 6 requirements: Docker Compose, Environment Injection, Container Images, K8s Manifests, Health, Documentation |

## Archive Contents

| Artifact | Status |
|----------|--------|
| proposal.md | ✅ |
| specs/ (9 domains) | ✅ |
| design.md | ✅ |
| tasks.md | ✅ (39/39 tasks complete) |
| verify-report.md | ✅ |
| exploration.md | ✅ |
| archive-report.md | ✅ (this file) |

## Deliverable Checklist (7 Layers)

| # | Layer | Component | Status |
|---|-------|-----------|--------|
| 1 | RAG / Vector Store | Pipeline: ingestion, embeddings, ChromaDB, cross-encoder reranker | ✅ |
| 2 | Tools / Agents | MCP 11 tools, LangGraph cyclic agent with 7 nodes | ✅ |
| 3 | LangGraph + LangSmith | StateGraph, intent routing, evidence gate, retry cap=2, LangSmith traces | ✅ |
| 4 | MCP / Tools server | In-process MCP with Pydantic validation, demo RBAC | ✅ |
| 5 | LLM (integration) | OpenCode Go (OpenAI-compatible), Gemini embeddings (HF fallback) | ✅ |
| 6 | Architecture + Docs | Mermaid diagrams, architecture doc, deploy README (204 lines) | ✅ |
| 7 | Portfolio + Alerts + Thesis | Bullmarket Excel/CSV parser, concentration, alerts, thesis lifecycle | ✅ |

**Additional layers implemented**: Technical scenarios (CEDEAR whitelist + 3 scenarios), Observability (audit log JSONL rotation, metrics, health), Conversational UI (Chainlit with sidebar), Deployment (Docker Compose + K8s manifests)

## Source of Truth Updated

The following main specs reflect the final behavior:
- `openspec/specs/rag-pipeline/spec.md`
- `openspec/specs/cyclic-agent/spec.md`
- `openspec/specs/mcp-financial-tools/spec.md`
- `openspec/specs/portfolio-analysis/spec.md`
- `openspec/specs/technical-scenarios/spec.md`
- `openspec/specs/price-alerts/spec.md`
- `openspec/specs/investment-thesis/spec.md`
- `openspec/specs/observability/spec.md`
- `openspec/specs/deployment/spec.md`

## Branch State

**Active branch**: `feat/invertranca-deployment`

## Deferred Items / Future Work

| Item | Priority | Notes |
|------|----------|-------|
| Migrate LangChain deprecated imports | Low | Standalone packages `langchain-huggingface`, `langchain-chroma` |
| Remove Compose v2 `version` field | Low | Ignored by Compose v2 |
| Add `--cov` coverage threshold | Low | Suggested minimum 70% |
| Add PVC manifests for K8s | Low | PVCs documented as prerequisites but not included as files |
| Real-time Argentine price feeds | Out of scope | yfinance US underlyings only for MVP |
| Multi-user auth | Out of scope | RBAC demo with `user_id="demo"` |
| TLS/ingress for K8s | Out of scope | Documented as manual step |
| AI Engineering course PDFs | User-provided | Not included in repo; `scripts/ingest_pdfs.py` available |

## Verification of Success Criteria

- ✅ "¿Qué es una caución?" → PDF citations returned via RAG pipeline
- ✅ Upload Bullmarket Excel → allocation + concentration + omitted count
- ✅ "Analizá META en diario" → 3 scenarios (alcista/base/bajista) + draft label
- ✅ Create alert → on-demand alert evaluation
- ✅ Create thesis → close → outcome comparison
- ✅ `docker compose up` + LangSmith trace

## Known Limitations

1. **yfinance rate limits**: SQLite cache with TTL; stale data fallback
2. **Single-user only**: Demo RBAC with `user_id="demo"`
3. **K8s educational only**: No TLS/ingress automation
4. **PDFs not included**: User must `scripts/ingest_pdfs.py`
5. **Embeddings API-dependent**: Gemini primary, HuggingFace local fallback

## SDD Cycle Complete

The `invertranca-ai` change has been fully planned, explored, specified, designed, implemented, verified, and archived. All 8 phases delivered with 277 passing tests across 9 test modules. Architecture decisions followed the design doc. All 3 verification warnings resolved. The project is ready for evaluation.
