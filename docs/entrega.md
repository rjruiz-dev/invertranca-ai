# Checklist de entrega — InverTranca AI MVP

Este documento mapea cada capa requerida del curso de AI Engineering
al componente de InverTranca AI que la implementa.

## Las 7 capas del curso

| # | Capa | Componente | Archivos clave | Estado |
|---|------|------------|----------------|--------|
| 1 | **RAG / Vector Store** | Pipeline de ingestión, embeddings, búsqueda vectorial y re-ranking | `retrieval/ingest.py`, `retrieval/embedder.py`, `retrieval/vector_store.py`, `ranking/reranker.py` | ✅ |
| 2 | **Tools / Agentes** | Herramientas MCP y agente cíclico LangGraph | `adaptadores_mcp/`, `agente/state.py`, `agente/nodes.py`, `agente/graph_builder.py` | ✅ |
| 3 | **LangGraph + LangSmith** | Grafo de estados con 7 nodos, trazabilidad completa | `agente/graph_builder.py`, `observabilidad/langsmith_config.py` | ✅ |
| 4 | **MCP / Tools server** | Servidor MCP en proceso con 10 herramientas financieras | `adaptadores_mcp/mcp_server.py`, `adaptadores_mcp/tools/` | ✅ |
| 5 | **LLM (integración)** | Integración con OpenCode Go (OpenAI-compatible) y Gemini (embeddings) | `agente/nodes.py` (función `_call_llm`), `config/settings.py` | ✅ |
| 6 | **Arquitectura y Documentación** | Documentación de arquitectura con diagramas Mermaid, README humanizado | `docs/arquitectura.md`, `README.md`, `despliegue/README.md` | ✅ |
| 7 | **Portfolio + Alerts + Hipótesis** | Subida de Excel Bullmarket, análisis de concentración, alertas, tesis | `portfolio/`, `adaptadores_mcp/tools/portfolio.py`, `adaptadores_mcp/tools/alerts.py`, `adaptadores_mcp/tools/thesis.py` | ✅ |

## Capas adicionales (no requeridas pero implementadas)

| Capa | Componente | Archivos clave | Estado |
|------|------------|----------------|--------|
| **Escenarios técnicos** | CEDEAR whitelist + escenarios alcista/base/bajista | `orquestacion/scenarios.py`, `orquestacion/cedears.py` | ✅ |
| **Observabilidad** | LangSmith traces, audit log JSON Lines, métricas, health checks | `observabilidad/langsmith_config.py`, `observabilidad/audit.py`, `observabilidad/metrics.py` | ✅ |
| **UI conversacional** | Chainlit con sidebar, quick actions, streaming | `ui/app.py`, `.chainlit/config.toml` | ✅ |
| **Deployment** | Docker Compose + Kubernetes manifests | `despliegue/docker/`, `despliegue/kubernetes/` | ✅ |

## Verificación funcional

Cada criterio de éxito del proposal:

- [x] "¿Qué es una caución?" → PDF citations — probado en Phase 2
- [x] Upload Bullmarket Excel → concentration + omitted count — probado en Phase 4
- [x] "Analizá META en diario" → scenarios + draft label — probado en Phase 6
- [x] Create alert → evaluate all — probado en Phase 3
- [x] Create thesis → close → outcome comparison — probado en Phase 3
- [x] `docker compose up` + LangSmith trace — probado en Phase 7/8

## Tests

- **243 tests** en el último checkpoint (Phase 7), todos pasando
- Tests adicionales de Phase 8: validación de manifiestos K8s
- Cobertura: unit tests (herramientas, validadores, parser), integration tests (API endpoints, RAG pipeline), E2E (flujos completos del agente)

## Limitaciones conocidas

1. **yfinance rate limits**: las cotizaciones tienen cache en SQLite con TTL; si yfinance está caído, el sistema usa datos stale
2. **Sin autenticación multi-usuario**: RBAC demo con `user_id="demo"`; no hay login real
3. **K8s sin TLS/ingress**: los manifiestos son educativos; en producción necesitarían cert-manager, ingress controller
4. **PDFs del curso no incluidos en el repo**: el usuario debe proveer sus propios PDFs y ejecutar `scripts/ingest_pdfs.py`
5. **Embeddings dependen de API externa**: Gemini primary; si falla, cae a HuggingFace local

## Estado general del MVP

**100% completado** — las 8 fases están implementadas, testeadas y documentadas.

- Fase 1: Foundation ✅
- Fase 2: RAG Pipeline ✅
- Fase 3: MCP Tools ✅
- Fase 4: Portfolio Analysis ✅
- Fase 5: Cyclic Agent ✅
- Fase 6: LLM + UI ✅
- Fase 7: Observability ✅
- Fase 8: Deployment + Docs ✅
