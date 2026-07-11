# InverTranca AI

Un asistente de IA para inversores argentinos que no ejecuta órdenes ni promete rendimientos, pero sí ayuda a entender, analizar y pensar mejor las decisiones de inversión.

InverTranca AI combina el material de los cursos de inversiones (tus PDFs) con datos de mercado, análisis de cartera y un agente conversacional. La idea es que puedas preguntarle cosas como:

- "¿Qué es una caución y para qué sirve?"
- "¿Cómo está conformada mi cartera y qué riesgos tiene?"
- "¿Qué escenarios podrían darse con este CEDEAR?"

Y que siempre sepas de dónde sacó la respuesta.

> **Nota importante:** esto es una herramienta educativa y de análisis. No es asesoramiento financiero. No compra, no vende y no predice el futuro.

---

## Estado actual: Phase 7 — Observability

La base, el motor de búsqueda, el agente conversacional, el análisis de cartera y la interfaz ya están firmes. Ahora el sistema tiene visibilidad completa: cada invocación del agente queda registrada en LangSmith (si configuraste la API key) y en un audit log local en formato JSON Lines. Además, el endpoint `/health` ahora verifica que SQLite y ChromaDB estén funcionando, y el nuevo endpoint `/metrics` te deja ver en tiempo real cuántas consultas se hicieron, qué intenciones se usaron, cuántas veces falló la puerta de evidencia y el tiempo promedio de respuesta.

Lo que funciona hoy:

- **Observabilidad completa** (`observabilidad/`): LangSmith tracing con metadata enriquecida, audit log en JSON Lines con rotación diaria y retención de 30 días, métricas en memoria con snapshot via `/metrics`, y health checks reales de SQLite y ChromaDB.
- **Trazas en LangSmith** (`observabilidad/langsmith_config.py`): cuando configurás `LANGSMITH_API_KEY`, cada invocación del grafo genera una traza con metadata: `thread_id`, intent, tools_called, response_time_ms, token_estimate y run_id. Si no ponés la key, simplemente no pasa nada — no hay errores ni warnings molestos.
- **Audit log local** (`observabilidad/audit.py`): cada ejecución escribe una línea JSON a `data/audit/invertranca-ai-{fecha}.jsonl`. El registro incluye timestamp, thread_id, intent, nodos visitados, herramientas usadas, resumen de entrada y salida, estado de la puerta de evidencia, y errores si los hubo. La rotación es diaria y los archivos de más de 30 días se borran solos.
- **Métricas** (`observabilidad/metrics.py`): contadores en memoria para total_requests, avg_response_time_ms, requests_by_intent, evidence_gate_failures y tool_call_errors. Se actualizan en cada `/chat` y se exponen en `GET /metrics`.
- **Health check real** (`GET /health`): ahora verifica que SQLite y ChromaDB estén alcanzables. Si algo falla, el status baja a `"degraded"` pero la API sigue respondiendo (HTTP 200). También reporta si LangSmith está configurado o no.
- **Interfaz Chainlit** (`ui/app.py`): chat con bienvenida, botones de acción rápida ("Analizar activo", "Revisar cartera", "Aprender concepto", "Cargar contexto"), streaming de respuestas desde el agente, subida de archivos Excel/CSV para cartera, y campo de contexto para noticias o datos propios.
- **Agente cíclico LangGraph** (`agente/`): máquina de estados con 7 nodos — router, ask_missing, retrieve, tool_executor, generate, evidence_gate y respond.
- **Enrutamiento por intención**: el agente detecta si tu pregunta es educativa, sobre tu cartera, un activo, una alerta, una hipótesis, una comparación o contexto propio. Clasificación por palabras clave, sin usar tokens del LLM. Con fallback opcional al LLM para casos de baja confianza.
- **Integración LLM** (`agente/nodes.py`): el nodo `generate` llama al LLM configurado (OpenCode Go, endpoint OpenAI-compatible) para generar respuestas y escenarios.
- **Escenarios técnicos** (`orquestacion/scenarios.py`): generación de tres escenarios (alcista, base, bajista) para cualquier CEDEAR del universo soportado. Basado en EMA 20/50/200, RSI 14, MACD y ATR.
- **CEDEAR whitelist** (`orquestacion/cedears.py`): 39 CEDEARs mapeados a sus subyacentes de EE.UU.
- **Seguimiento de datos faltantes**, **orquestación de herramientas**, **puerta de evidencia**, **persistencia de conversaciones**, **10 herramientas MCP**, **subida de portfolio**, **parser de Bullmarket**, **RBAC demo**.
- **243 tests** (23 nuevos en Phase 7) cubriendo LangSmith, audit log, métricas, health checks, y todos los flujos previos intactos.
- **FastAPI** con `/health`, `/metrics`, `/portfolio/upload` y `/chat`, **SQLite** con esquema completo, **ChromaDB** con búsqueda vectorial, **pipeline RAG** con embeddings y re-rank.

---

## Cómo levantar el proyecto

Solo necesitás tener Docker Desktop corriendo con soporte para WSL2.

Desde una terminal de Ubuntu (WSL):

```bash
cd /home/rjr/laboratorio/proyectos/invertranca-ai
cp .env.example .env
docker compose up -d
```

Esperá unos segundos y probá:

```bash
curl http://localhost:8000/health
```

Si ves `{"status":"ok"}`, todo está andando.

Para bajar los servicios:

```bash
docker compose down
```

---

## Arquitectura, en criollo

```
Vos escribís en el chat (Chainlit)
           ↓
    FastAPI recibe el mensaje
           ↓
    LangGraph decide qué necesita:
           ├─ buscar en los PDFs (ChromaDB)
           ├─ consultar precios o indicadores (MCP + yfinance)
           ├─ analizar tu cartera (SQLite)
           └─ guardar una hipótesis o alerta (SQLite)
           ↓
    LangSmith y el audit log registran todo para que podamos confiar en la respuesta
```

---

## Estructura del proyecto

```
invertranca-ai/
├── api/                # Endpoints de FastAPI
├── config/             # Configuración centralizada y logging
├── portfolio/          # Subida, parseo y análisis de cartera (Phase 4)
├── retrieval/          # Carga de PDFs y búsqueda vectorial (Phase 2)
├── ranking/            # Re-ranker para priorizar mejores respuestas (Phase 2)
├── orquestacion/       # Cadenas de LangChain
├── agente/             # Agente cíclico con LangGraph (Phase 5)
├── adaptadores_mcp/    # Herramientas financieras propias (Phase 3)
├── observabilidad/     # Trazas, métricas y audit log (Phase 7)
├── despliegue/         # Docker y manifiestos de Kubernetes (Phase 8)
├── ui/                 # Interfaz con Chainlit (Phase 6)
├── data/               # SQLite y ChromaDB
├── tests/              # Tests
└── scripts/            # Scripts de utilidad, como ingestión de PDFs
```

---

## Qué viene después

| PR | Phase | Estado |
|----|-------|--------|
| PR 1 | Foundation | ✅ Completado — scaffold, config, SQLite, `/health` |
| PR 2a | RAG Core | ✅ Completado — ingestión, embeddings, vector store, reranker |
| PR 2b | RAG CLI + Tests | ✅ Completado — CLI de ingestión PDFs, fixtures |
| PR 3a | MCP Core Tools | ✅ Completado — 2 herramientas (quotes, indicators), validación Pydantic |
| PR 3b | MCP Portfolio Tools | ✅ Completado — portfolio, alerts, thesis, comparison |
| PR 4 | Portfolio Analysis | ✅ Completado — upload de Excel, parser Bullmarket, asignación y concentración |
| PR 5 | Cyclic Agent | ✅ Completado — LangGraph router, 7 intenciones, follow-ups, evidence gate, `/chat` |
| PR 6a | LLM + Scenarios | ✅ Completado — CEDEAR whitelist, escenarios técnicos, integración LLM OpenCode Go |
| PR 6b | Chainlit UI + Docker | ✅ Completado — interfaz Chainlit, docker-compose UI service |
| PR 7 | Observability | ✅ Completado — LangSmith traces, audit log JSON Lines, `/metrics`, `/health` con checks reales |
| PR 8 | Deployment | ⬜ Pendiente — Docker, K8s, docs |

---

## Un aviso sobre los datos

Los precios de CEDEARs y activos de EE.UU. vienen de **yfinance**. Los datos de instrumentos argentinos (bonos, LECAPs, tipo de cambio CCL, inflación) se manejan con archivos estáticos o valores que vos mismo podés cargar. No esperes cotizaciones en tiempo real: este asistente piensa en semanas y meses, no en segundos.
