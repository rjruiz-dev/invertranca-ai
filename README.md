# InverTranca AI

![Python](https://img.shields.io/badge/python-3.11-blue)
![Tests](https://img.shields.io/badge/tests-302%20passing-green)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

Un asistente de IA para inversores argentinos que no ejecuta órdenes ni promete rendimientos, pero sí ayuda a entender, analizar y pensar mejor las decisiones de inversión.

InverTranca AI combina el material de los cursos de inversiones (tus PDFs) con datos de mercado, análisis de cartera y un agente conversacional. La idea es que puedas preguntarle cosas como:

- "¿Qué es una caución y para qué sirve?"
- "¿Cómo está conformada mi cartera y qué riesgos tiene?"
- "¿Qué escenarios podrían darse con este CEDEAR?"

Y que siempre sepas de dónde sacó la respuesta.

> **Nota importante:** esto es una herramienta educativa y de análisis. No es asesoramiento financiero. No compra, no vende y no predice el futuro.

---

## Estado actual: MVP completo ✅

InverTranca AI está completo. Las 8 fases del plan están implementadas, testeadas y documentadas. El sistema levanta con `docker compose up`, expone una interfaz conversacional en Chainlit, y viene con manifiestos de Kubernetes listos para demostración. Las 7 capas requeridas del curso están cubiertas y verificadas — el detalle está en `docs/entrega.md`.

Lo que funciona hoy:

- **Observabilidad completa** (`observabilidad/`): LangSmith tracing, Arize Phoenix traces, audit log en JSON Lines con rotación diaria y retención de 30 días, métricas en memoria con snapshot via `/metrics`, y health checks reales de SQLite y ChromaDB.
- **Trazas en LangSmith** (`observabilidad/langsmith_config.py`): cuando configurás `LANGSMITH_API_KEY`, cada invocación del grafo genera una traza con metadata: `thread_id`, intent, tools_called, response_time_ms, token_estimate y run_id. Si no ponés la key, simplemente no pasa nada — no hay errores ni warnings molestos.
- **Trazas en Arize Phoenix** (`observabilidad/arize_config.py`): cuando configurás `PHOENIX_ENABLED=true`, el API levanta un collector en proceso, instrumenta automáticamente LangChain/LangGraph y agrega spans manuales en los nodos del agente. Accedé a la UI en `http://localhost:6006` o mediante `GET /phoenix`. Si no lo habilitás, la API funciona igual.
- **Audit log local** (`observabilidad/audit.py`): cada ejecución escribe una línea JSON a `data/audit/invertranca-ai-{fecha}.jsonl`. El registro incluye timestamp, thread_id, intent, nodos visitados, herramientas usadas, resumen de entrada y salida, estado de la puerta de evidencia, y errores si los hubo. La rotación es diaria y los archivos de más de 30 días se borran solos.
- **Métricas** (`observabilidad/metrics.py`): contadores en memoria para total_requests, avg_response_time_ms, p95_response_time_ms, requests_by_intent, evidence_gate_failures, tool_call_errors, hallucination_rate, total_tokens, avg_tokens_per_request, total_cost y avg_cost_per_request. Se actualizan en cada `/chat` y se exponen en `GET /metrics`.
- **Health check real** (`GET /health`): ahora verifica que SQLite y ChromaDB estén alcanzables. Si algo falla, el status baja a `"degraded"` pero la API sigue respondiendo (HTTP 200). También reporta si LangSmith y Arize Phoenix están configurados.
- **Interfaz Chainlit** (`ui/app.py`): chat con bienvenida, botones de acción rápida ("Analizar activo", "Revisar cartera", "Aprender concepto", "Cargar contexto"), streaming de respuestas desde el agente, subida de archivos Excel/CSV para cartera, y campo de contexto para noticias o datos propios.
- **Agente cíclico LangGraph** (`agente/`): máquina de estados con 7 nodos — router, ask_missing, retrieve, tool_executor, generate, evidence_gate y respond.
- **Enrutamiento por intención**: el agente detecta si tu pregunta es educativa, sobre tu cartera, un activo, una alerta, una hipótesis, una comparación o contexto propio. Clasificación por palabras clave, sin usar tokens del LLM. Con fallback opcional al LLM para casos de baja confianza.
- **Integración LLM** (`agente/nodes.py`): el nodo `generate` llama al LLM configurado (OpenCode Go, endpoint OpenAI-compatible) para generar respuestas y escenarios.
- **Escenarios técnicos** (`orquestacion/scenarios.py`): generación de tres escenarios (alcista, base, bajista) para cualquier CEDEAR del universo soportado. Basado en EMA 20/50/200, RSI 14, MACD y ATR.
- **CEDEAR whitelist** (`orquestacion/cedears.py`): 39 CEDEARs mapeados a sus subyacentes de EE.UU.
- **Seguimiento de datos faltantes**, **orquestación de herramientas**, **puerta de evidencia**, **persistencia de conversaciones**, **10 herramientas MCP**, **subida de portfolio**, **parser de Bullmarket**, **RBAC demo**.
- **302 tests** cubriendo routing, agente, RAG, herramientas MCP, portfolio, observabilidad, health checks y todos los flujos previos intactos.
- **FastAPI** con `/health`, `/metrics`, `/portfolio/upload` y `/chat`, **SQLite** con esquema completo, **ChromaDB** con búsqueda vectorial, **pipeline RAG** con embeddings y re-rank.

---

## Cómo levantar el proyecto

Solo necesitás tener Docker Desktop corriendo con soporte para WSL2.

```bash
# 1. Clonar el repo y entrar a la carpeta
cd invertranca-ai

# 2. Copiar y completar las variables de entorno
cp .env.example .env
# Editá .env y completá al menos OPENAI_API_KEY

# 3. Levantar los servicios
docker compose up -d --build

# 4. Verificar que todo esté sano
curl http://localhost:8000/health
# Esperado: {"status":"ok",...}
```

Para bajar los servicios:

```bash
docker compose down
```

> **Nota:** la primera vez descarga modelos de HuggingFace y construye las imágenes, así que puede tardar varios minutos.

---

## Cómo probarlo

### 1. Pregunta educativa con RAG

```bash
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"¿Qué es una caución?","thread_id":"test-1","user_id":"demo"}'
```

Debería responder con una explicación y citas del material del curso.

### 2. Subir tu cartera de Bullmarket

Descargá tu Excel de "Cuenta Corriente" de Bullmarket y subilo:

```bash
curl -s -X POST http://localhost:8000/portfolio/upload \
  -F "file=@Cuenta_Corriente.xlsx" \
  -F "user_id=demo"
```

La subida es **idempotente**: si subís el mismo archivo dos veces, las operaciones anteriores se reemplazan y el valor de la cartera no se duplica.

### 3. Preguntar sobre tu cartera

```bash
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"¿Qué riesgos tiene mi cartera?","thread_id":"test-2","user_id":"demo"}'
```

### 4. Métricas y observabilidad

```bash
curl http://localhost:8000/metrics
```

---

## Seguridad de credenciales

- **Las credenciales NO viajan en el repo.** El archivo `.env` está en `.gitignore` y nunca se commitean.
- `.env.example` contiene solo valores de ejemplo (`your-opencode-go-api-key`). Revisalo antes de publicar el repo.
- Para Kubernetes y Cloud Run se usan Secrets (`secret.yaml` y Google Secret Manager); los manifiestos de ejemplo tienen placeholders.

---

## Variables de entorno

Copiá `.env.example` a `.env` y completá al menos las obligatorias:

| Variable | Requerida | Descripción |
|---|---|---|
| `OPENAI_API_KEY` | Sí | API key para el LLM vía OpenCode Go (endpoint OpenAI-compatible). |
| `OPENAI_BASE_URL` | Sí | URL base del endpoint, ej. `https://opencode-go.com/v1`. |
| `LLM_MODEL` | No | Modelo a usar; default `deepseek-v4-pro`. |
| `LLM_MAX_TOKENS` | No | Límite de tokens de salida; default `4096`. |
| `LLM_COST_PER_1M_TOKENS` | No | Costo estimado por 1M tokens; default `0.0`. |
| `LANGSMITH_API_KEY` | No | Si está seteada, envía trazas a LangSmith. |
| `LANGSMITH_PROJECT` | No | Nombre del proyecto en LangSmith; default `invertranca-ai`. |
| `PHOENIX_ENABLED` | No | `true` para levantar el collector y UI de Arize Phoenix; default `false`. |
| `PHOENIX_PORT` | No | Puerto de la UI de Phoenix; default `6006`. |
| `GEMINI_API_KEY` | No* | Para embeddings vía Gemini; si no, usa HuggingFace local. |
| `HF_TOKEN` | No | Token de HuggingFace (opcional, para modelos restringidos). |
| `CHROMA_HOST` / `CHROMA_PORT` | No | Host y puerto de ChromaDB; defaults para Docker Compose. |

\* Requerida solo si no querés depender del fallback local de HuggingFace.

---

## Opciones de despliegue

El proyecto se puede desplegar de tres formas:

| Opción | Archivos | Cuándo usarla |
|---|---|---|
| **Docker Compose** | `docker-compose.yml`, `despliegue/docker/` | Desarrollo local y demos rápidas. |
| **Kubernetes** | `despliegue/kubernetes/` | Demo educativa en clúster local (Kind, Minikube, Docker Desktop K8s). Incluye PVCs persistentes. |
| **Cloud Run (serverless)** | `despliegue/serverless/cloud-run/` | MVP sin servidor administrado. Requiere ChromaDB hospedado externamente. |

Ver instrucciones detalladas en [`despliegue/README.md`](despliegue/README.md).

---

## Observabilidad y métricas

Una vez levantado el sistema:

- **Documentación interactiva de la API**: `http://localhost:8000/docs` (Swagger generado por FastAPI).
- **Health check**: `GET /health` verifica SQLite, ChromaDB y LangSmith.
- **Métricas**: `GET /metrics` expone contadores en JSON:

```json
{
  "status": "ok",
  "data": {
    "total_requests": 42,
    "avg_response_time_ms": 185.25,
    "p95_response_time_ms": 250.0,
    "requests_by_intent": {"educativa": 20, "activo": 12, "comparacion": 5, "cartera": 5},
    "evidence_gate_failures": 3,
    "hallucination_rate": 0.0714,
    "total_tokens": 38000,
    "avg_tokens_per_request": 904.76,
    "total_cost": 0.0076,
    "avg_cost_per_request": 0.000181
  }
}
```

Además, cada ejecución del grafo deja una traza en LangSmith (si está configurado), una traza en Arize Phoenix (si `PHOENIX_ENABLED=true`), y un registro en `data/audit/invertranca-ai-{fecha}.jsonl`.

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
    LangSmith, Arize Phoenix y el audit log registran todo para que podamos confiar en la respuesta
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
├── despliegue/         # Dockerfiles, docker-compose, K8s manifests, deployment README
├── ui/                 # Interfaz con Chainlit (Phase 6)
├── data/               # SQLite y ChromaDB
├── tests/              # Tests
└── scripts/            # Scripts de utilidad, como ingestión de PDFs
```

---

## Documentación del proyecto

- [`docs/arquitectura.md`](docs/arquitectura.md) — decisiones arquitectónicas, diagramas y flujos (documentación interna para desarrolladores).
- [`docs/entrega.md`](docs/entrega.md) — checklist de entrega y estado de cada capa del curso.
- [`docs/guia-personal.md`](docs/guia-personal.md) — guía de estudio con conceptos, errores resueltos y decisiones tomadas.

---

## Pendientes conocidos

- Ninguno crítico. La subida de cartera ahora es idempotente por usuario.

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
| PR 8 | Deployment | ✅ Completado — Dockerfiles hardened, K8s manifests, deployment README, docs/entrega.md |

---

## Un aviso sobre los datos

Los precios de CEDEARs y activos de EE.UU. vienen de **yfinance**. Los datos de instrumentos argentinos (bonos, LECAPs, tipo de cambio CCL, inflación) se manejan con archivos estáticos o valores que vos mismo podés cargar. No esperes cotizaciones en tiempo real: este asistente piensa en semanas y meses, no en segundos.
