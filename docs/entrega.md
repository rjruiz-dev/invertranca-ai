# Checklist de entrega — InverTranca AI MVP

Este documento mapea cada capa requerida del curso de AI Engineering
al componente de InverTranca AI que la implementa.

## Las 7 capas del curso

| # | Capa | Componente | Archivos clave | Estado |
|---|------|------------|----------------|--------|
| 1 | **RAG / Vector Store** | Pipeline de ingestión, embeddings, búsqueda vectorial y re-ranking | `retrieval/ingest.py`, `retrieval/embedder.py`, `retrieval/vector_store.py`, `ranking/reranker.py` | ✅ |
| 2 | **Tools / Agentes** | Herramientas MCP y agente cíclico LangGraph | `adaptadores_mcp/`, `agente/state.py`, `agente/nodes.py`, `agente/graph_builder.py` | ✅ |
| 3 | **LangGraph + LangSmith** | Grafo de estados con 7 nodos, trazabilidad completa | `agente/graph_builder.py`, `observabilidad/langsmith_config.py` | ✅ |
| 4 | **MCP / Tools server** | Servidor **en proceso** con 11 herramientas financieras: descubrimiento por JSON Schema, despacho validado con Pydantic, RBAC y contrato uniforme. Implementa el patrón MCP, no su transporte JSON-RPC — ver "Alcance de la capa MCP" abajo | `adaptadores_mcp/mcp_server.py`, `adaptadores_mcp/tools/`, `adaptadores_mcp/security.py` | ✅ |
| 5 | **LLM (integración)** | Integración con OpenCode Go (OpenAI-compatible) y Gemini (embeddings) | `agente/nodes.py` (función `_call_llm`), `config/settings.py` | ✅ |
| 6 | **Arquitectura y Documentación** | Documentación de arquitectura con diagramas Mermaid, README humanizado | `docs/arquitectura.md`, `README.md`, `despliegue/README.md` | ✅ |
| 7 | **Portfolio + Alerts + Hipótesis** | Subida de Excel Bullmarket, análisis de concentración, alertas, tesis | `portfolio/`, `adaptadores_mcp/tools/portfolio.py`, `adaptadores_mcp/tools/alerts.py`, `adaptadores_mcp/tools/thesis.py` | ✅ |

## Capas adicionales (no requeridas pero implementadas)

| Capa | Componente | Archivos clave | Estado |
|------|------------|----------------|--------|
| **Escenarios técnicos** | CEDEAR whitelist + escenarios alcista/base/bajista. Es la lógica de dominio que el agente orquesta; la coordinación LLM↔herramientas está en `agente/` — ver "Dónde vive la orquestación" abajo | `orquestacion/scenarios.py`, `orquestacion/cedears.py` | ✅ |
| **Observabilidad** | LangSmith traces, Arize Phoenix traces, audit log JSON Lines, métricas de latencia/tokens/costo/hallucination rate, health checks | `observabilidad/langsmith_config.py`, `observabilidad/arize_config.py`, `observabilidad/audit.py`, `observabilidad/metrics.py` | ✅ |
| **UI conversacional** | Chainlit con sidebar, quick actions, streaming | `ui/app.py`, `.chainlit/config.toml` | ✅ |
| **Deployment** | Docker Compose + manifiestos de Kubernetes (los 4 componentes) + Cloud Run. Scripts de automatización: `deploy.sh` (despliegue en orden, con espera por dependencia y `--dry-run`) y `scale.sh` (escalado manual). Escalado automático por CPU y memoria en `hpa-api.yaml` / `hpa-ui.yaml` | `despliegue/docker/`, `despliegue/kubernetes/`, `despliegue/serverless/cloud-run/` | ✅ |

## Verificación funcional

Cada criterio de éxito del proposal:

- [x] "¿Qué es una caución?" → PDF citations — probado en Phase 2
- [x] Upload Bullmarket Excel → concentration + omitted count — probado en Phase 4
- [x] "Analizá META en diario" → scenarios + draft label — probado en Phase 6
- [x] Create alert → evaluate all — probado en Phase 3
- [x] Create thesis → close → outcome comparison — probado en Phase 3
- [x] `docker compose up` + LangSmith trace — probado en Phase 7/8
- [x] Arize Phoenix activo por default + UI en `http://localhost:6006` — trazas de LangGraph visibles sin configuración extra

## Tests

- **434 tests** en el último checkpoint, todos pasando (1 skipped)
- Tests adicionales de Phase 8: validación de manifiestos K8s
- Tests del demo completo: endpoint `/library/topics`, agrupamiento de temas, y las guardas de `scripts/demo.py` (`tests/test_demo_script.py`)
- Cobertura: unit tests (herramientas, validadores, parser), integration tests (API endpoints, RAG pipeline), E2E (flujos completos del agente)

## Dos precisiones sobre el alcance

Ambas son deliberadas y se declaran acá para que se puedan evaluar por lo
que son, en vez de descubrirse abriendo una carpeta.

### Dónde vive la orquestación

La consigna pide "pipelines que coordinen llamadas a LLMs y herramientas".
Esa coordinación existe y funciona, pero está en **`agente/`**, no en
`orquestacion/`.

El grafo de LangGraph (`agente/graph_builder.py`) encadena
`router → retrieve → tool_executor → generate → evidence_gate → respond`:
`tool_executor_node` invoca las herramientas MCP vía `call_tool()` y
`generate_node` llama al LLM con el contexto recuperado. Ese es el pipeline.

`orquestacion/` guarda la lógica de dominio que el grafo consume: la
generación de escenarios técnicos y el universo de CEDEARs.

El proyecto usa LangChain como base — `langchain-core` para el modelo de
mensajes y documentos, `langchain-chroma` para el vector store,
`langgraph` para el grafo — pero **no construye cadenas LCEL**
(`LLMChain`, `ChatPromptTemplate`, `RetrievalQA`). Un agente cíclico
necesita estados y transiciones condicionales, no una secuencia lineal; por
eso el flujo es un grafo y no una cadena. Es una decisión de diseño, no una
omisión.

### Alcance de la capa MCP

`adaptadores_mcp/` implementa el **patrón** del Model Context Protocol:

- **Descubrimiento**: `list_tools()` devuelve las 11 herramientas con su
  JSON Schema.
- **Despacho validado**: `call_tool(name, arguments)` valida los argumentos
  con el modelo Pydantic de cada herramienta antes de ejecutarla.
- **Contrato uniforme**: toda respuesta es `{ok, data, error, meta}`.
- **Seguridad**: `security.validate_user_id()` es el único punto de control
  de acceso y rechaza cualquier `user_id` no autorizado; los tickers se
  sanitizan antes de llegar a las herramientas.

Lo que **no** implementa: JSON-RPC ni transporte stdio/SSE, y no usa la
librería oficial `mcp`. Es un servidor **en proceso**, así que un cliente
MCP externo no puede conectarse hoy — las herramientas se consumen desde el
mismo proceso que las expone.

La capa está aislada detrás de `list_tools`/`call_tool` precisamente para
que publicarla por JSON-RPC sea agregar un transporte encima, sin tocar las
herramientas ni su validación.

## Limitaciones conocidas

1. **yfinance rate limits**: las cotizaciones tienen cache en SQLite con TTL; si yfinance está caído, el sistema usa datos stale
2. **Sin autenticación multi-usuario**: RBAC demo con `user_id="demo"`; no hay login real
3. **K8s sin TLS/ingress**: los manifiestos son educativos; en producción necesitarían cert-manager, ingress controller
4. **Los manifiestos de Kubernetes no se ejecutaron contra un clúster real**: son válidos como YAML y los cubre `tests/test_deployment.py` (48 tests: esquema, namespace, límites de recursos, sondas), y `deploy.sh --dry-run` los valida contra un clúster cuando hay uno. Pero no hubo entorno Kubernetes disponible para aplicarlos de verdad. Docker Compose sí está verificado end-to-end. El HPA además requiere `metrics-server`, que tampoco se pudo comprobar
5. **Los PDFs del autor no viajan en el repo**: son material pago de un curso de inversiones y están excluidos de git. Para probar sin documentos propios hay fixtures sintéticos y `scripts/demo.py` (ver README, "No tenés documentos cargados: empezá por acá"). Para cargar material propio, `scripts/ingest_pdfs.py`
6. **Embeddings**: Gemini primero; sin `GEMINI_API_KEY` cae al modelo local de HuggingFace, que **debe ser multilingüe** (`paraphrase-multilingual-MiniLM-L12-v2` por default). Con un modelo solo-inglés sobre un corpus en español la recuperación devuelve fragmentos sin relación, y no da ningún error: la colección queda sellada con el modelo que la indexó y `embedding_model_mismatch()` avisa si se consulta con otro. Cambiar de modelo obliga a re-ingestar con `scripts/ingest_pdfs.py --reset`
7. **El demo comparte entorno con la app**: `scripts/demo.py` escribe en la misma colección de ChromaDB y la misma base SQLite que usa la app, porque un entorno aislado dejaría los datos del demo invisibles para la API y la UI. Mitigado con guardas explícitas: el script se niega a correr sobre datos existentes, hace backup de la base con `--force`, y revierte la ingestión con `--cleanup`
8. **Consultas de una sola palabra**: la búsqueda es semántica y un término aislado ("caución") aporta poco contexto, así que a veces no recupera su propio documento; la misma consulta como pregunta ("¿Qué es una caución?") sí lo hace. Los atajos de la interfaz construyen la pregunta automáticamente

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

---

## Checklist de cierre de entrega final

Resumen de los cinco puntos revisados para cerrar la entrega del MVP.

| Punto | Tema | Estado | Evidencia | Observaciones |
|-------|------|--------|-----------|---------------|
| 1 | Bug de routing | Completado | `agente/nodes.py` | Se quitó `"diferencia entre"` de las keywords de `educativa` para evitar empate con `comparacion`. 302 tests pasan, 0 fallas. |
| 2 | Arize | Completado | `observabilidad/arize_config.py`, `docker-compose.yml`, `config/settings.py`, `.env.example` | Phoenix corre como servicio propio (`arizephoenix/phoenix`) y la API le exporta trazas por OTLP, **activo por default** (`PHOENIX_ENABLED=true`): instrumenta LangChain/LangGraph y agrega spans manuales en los nodos del agente, sin configuración extra. Verificado end-to-end: UI en `localhost:6006` respondiendo y spans del grafo almacenados. |
| 3 | Métricas extendidas | Completado | `observabilidad/metrics.py`, `agente/nodes.py`, `agente/state.py`, `config/settings.py` | Nuevas métricas de latencia p95, tokens, costo y `hallucination_rate`. El token usage real se propaga desde `_call_llm` hacia `AgentState`, métricas y LangSmith. |
| 4 | PVCs de Kubernetes | Completado | `despliegue/kubernetes/pvc-data.yaml`, `despliegue/kubernetes/pvc-storage.yaml`, `despliegue/kubernetes/pvc-chroma.yaml`, `despliegue/README.md` | Tres claims creados: `invertranca-data-pvc` (5Gi), `invertranca-storage-pvc` (5Gi), `invertranca-chroma-pvc` (10Gi). |
| 5 | Serverless | Completado | `despliegue/serverless/cloud-run/` | Se eligió Google Cloud Run sobre AWS Lambda por contenedores FastAPI/Chainlit, timeouts más largos y sin adaptadores. |

### Detalle por punto

#### Punto 1 — Bug de routing

- **Estado:** Completado.
- **Evidencia:** `agente/nodes.py`.
- **Cambio:** La keyword `"diferencia entre"` se eliminó del listado de palabras clave de la intención `educativa` porque hacía que preguntas comparativas empataran entre `educativa` y `comparacion`.
- **Resultado:** El router ahora distingue correctamente ambas intenciones y la suite de tests llega a 302 tests pasando con 0 fallas.

#### Punto 2 — Arize

- **Estado:** Completado.
- **Evidencia:** `observabilidad/arize_config.py`, `observabilidad/__init__.py`, `api/main.py`, `agente/nodes.py`, `config/settings.py`, `pyproject.toml`, `.env.example`, `docker-compose.yml`, `despliegue/docker/docker-compose.yml`, `README.md`.
- **Cambios realizados:**
  - Se agregaron las dependencias `arize-phoenix>=4.0.0` y `openinference-instrumentation-langchain>=0.1.0`.
  - Se creó `observabilidad/arize_config.py` con `setup_arize()`, `is_arize_enabled()` y `trace_span()`.
  - Se inicializa Phoenix en el `lifespan` de FastAPI después de LangSmith.
  - Se instrumentan automáticamente las llamadas de LangChain/LangGraph.
  - Se agregaron spans manuales en `router_node`, `retrieve_node`, `generate_node` y `evidence_gate_node`.
  - Se expuso `GET /phoenix` como redirect a la UI y se incluyó el estado de Arize en `GET /health`.
  - Se expuso el puerto `${PHOENIX_PORT:-6006}` en los archivos `docker-compose.yml`.
  - Se documentó en `README.md` y `docs/entrega.md`.
- **Comportamiento por default:** `PHOENIX_ENABLED=true` en `config/settings.py` y en `.env.example`, de modo que la instrumentación que pide la entrega esté visible sin pasos adicionales: `docker compose up` alcanza para ver las trazas en `http://localhost:6006`. El costo es un contenedor más y el puerto ocupado; se desactiva con `PHOENIX_ENABLED=false`.
- **Por qué un servicio y no in-process:** arrancar Phoenix dentro del proceso de la API con `px.launch_app()` falla con *"server took too long to start"* — en el primer arranque descarga un runtime WASM e inicializa un sandbox, y no llega a su propio timeout, que no es configurable. Un contenedor dedicado arranca a su ritmo y es la forma en que Phoenix se usa fuera de un notebook.

#### Punto 3 — Métricas extendidas

- **Estado:** Completado.
- **Evidencia:** `observabilidad/metrics.py`, `agente/nodes.py`, `agente/state.py`, `config/settings.py`, `observabilidad/langsmith_config.py`.
- **Nuevas métricas en `/metrics`:**
  - `hallucination_rate`
  - `p95_response_time_ms`
  - `total_tokens`
  - `avg_tokens_per_request`
  - `total_cost`
  - `avg_cost_per_request`
- **Propagación de tokens:** `_call_llm` recibe el uso real de tokens desde la respuesta del proveedor, lo guarda en `AgentState`, lo envía a LangSmith y al finalizar la request `record_request` actualiza los contadores de métricas.
- **Costo:** `LLM_COST_PER_1M_TOKENS` en `config/settings.py` permite estimar el costo por request.

#### Punto 4 — PVCs de Kubernetes

- **Estado:** Completado.
- **Evidencia:** `despliegue/kubernetes/pvc-data.yaml`, `despliegue/kubernetes/pvc-storage.yaml`, `despliegue/kubernetes/pvc-chroma.yaml`, `despliegue/README.md`.
- **Claims creados:**
  - `invertranca-data-pvc` — 5Gi para SQLite y PDFs.
  - `invertranca-storage-pvc` — 5Gi para audit logs y archivos subidos.
  - `invertranca-chroma-pvc` — 10Gi para datos vectoriales de ChromaDB.
- **Documentación:** `despliegue/README.md` incluye el paso de aplicar los PVCs antes de desplegar API y ChromaDB.

#### Punto 5 — Serverless

- **Estado:** Completado.
- **Evidencia:** `despliegue/serverless/cloud-run/api-service.yaml`, `despliegue/serverless/cloud-run/ui-service.yaml`, `despliegue/serverless/cloud-run/README.md`, `despliegue/README.md`.
- **Elección:** Google Cloud Run.
- **Razones para elegir Cloud Run sobre AWS Lambda:**
  - FastAPI y Chainlit ya corren en contenedores; no hay que reescribir handlers.
  - Cloud Run soporta timeouts más largos (hasta 5 minutos en la configuración actual).
  - No requiere adaptadores ni ajustes al modelo de invocación serverless de Lambda.
- **Limitación:** ChromaDB debe hospedarse externamente (Chroma Cloud, vector DB administrada o una instancia persistente aparte), ya que Cloud Run no ofrece volúmenes locales persistentes.

---

## Estado final del MVP

El proyecto InverTranca AI cumple con los requisitos de entrega del curso de AI Engineering. La revisión final se completó exitosamente:

- **Tests:** 434 passed, 1 skipped, 1 warning (~35 s; la suite no hace llamadas a servicios externos).
- **Docker Compose:** los 3 servicios (`api`, `ui`, `chromadb`) levantan healthy.
- **Health check:** SQLite, ChromaDB, LangSmith y Arize reportan estado correcto.
- **Endpoints validados:** `/health`, `/metrics`, `/chat`, `/portfolio/upload`.
- **Flujos probados:**
  - Pregunta educativa con RAG y citas (`¿Qué es una caución?`).
  - Análisis de cartera con posiciones netas, top 5, desglose por clase de activo y advertencia de concentración.
- **Documentación:** README principal, arquitectura, guía personal y deployment README actualizados.

### Cómo ejecutar el proyecto

```bash
cd /home/rjr/laboratorio/proyectos/invertranca-ai
cp .env.example .env
# Completar OPENAI_API_KEY y opcionalmente GEMINI_API_KEY / LANGSMITH_API_KEY
docker compose up -d --build
```

Verificar:

```bash
curl http://localhost:8000/health
```

Abrir la UI:

```bash
http://localhost:8501
```

### Observabilidad

- **LangSmith:** habilitar con `LANGSMITH_API_KEY` y `LANGCHAIN_TRACING_V2=true`.
- **Arize Phoenix:** activo por default; UI en `http://localhost:6006` (o `GET /phoenix`). Desactivar con `PHOENIX_ENABLED=false`.
- **Métricas:** `GET /metrics` expone latencia, tokens, costo y `hallucination_rate`.

### Pendientes conocidos futuros

- El warning de Starlette/httpx es cosmético y no afecta funcionalidad.
- El análisis de cartera usa posiciones netas calculadas desde el Excel de "Cuenta Corriente"; para una tenencia exacta al día de hoy conviene usar un archivo de posición actual del broker.
- Cloud Run requiere ChromaDB hospedado externamente; no es un despliegue full local.
