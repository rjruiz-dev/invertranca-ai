# InverTranca AI

![Python](https://img.shields.io/badge/python-3.11-blue)
![Tests](https://img.shields.io/badge/tests-421%20passing-green)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

Un asistente de IA para inversores argentinos que no ejecuta órdenes ni promete rendimientos, pero sí ayuda a entender, analizar y pensar mejor las decisiones de inversión.

InverTranca AI combina tus propios PDFs sobre inversiones —apuntes, cursos, informes— con datos de mercado, análisis de cartera y un agente conversacional. La idea es que puedas preguntarle cosas como:

- "¿Qué es una caución y para qué sirve?"
- "¿Cómo está conformada mi cartera y qué riesgos tiene?"
- "¿Qué escenarios podrían darse con este CEDEAR?"

Y que siempre sepas de dónde sacó la respuesta.

> **Nota importante:** esto es una herramienta educativa y de análisis. No es asesoramiento financiero. No compra, no vende y no predice el futuro.

---

## Qué hace

- **Responde preguntas sobre los documentos que le cargues** citando el PDF y la página de donde salió cada dato. Si no encuentra evidencia, lo dice en vez de inventar.
- **Analiza tu cartera real** desde el Excel de "Cuenta Corriente" de Bullmarket: posiciones netas, reparto por ticker y por clase de activo, y aviso cuando algo concentra demasiado.
- **Arma escenarios técnicos** —alcista, base y bajista— para 39 CEDEARs, usando EMA, RSI, MACD y ATR.
- **Guarda alertas de precio e hipótesis de inversión**, y después te deja comparar qué pasó contra lo que creías que iba a pasar.
- **Conversa por una interfaz web o por API**, manteniendo el hilo entre mensajes.
- **Registra todo lo que hace**: trazas en LangSmith y Arize Phoenix, un audit log local en JSON Lines y métricas de latencia, tokens, costo y tasa de alucinaciones.

Por debajo: FastAPI, un agente cíclico en LangGraph de 7 nodos, ChromaDB para el RAG, SQLite para cartera y estado, 11 herramientas MCP propias y Chainlit para la interfaz. **421 tests** cubren todo eso.

El detalle de cómo está construido está en [`docs/arquitectura.md`](docs/arquitectura.md), y el mapeo contra los requisitos del curso en [`docs/entrega.md`](docs/entrega.md).

> **Estado:** MVP completo. Las 8 fases del plan están implementadas, testeadas y documentadas, y las 7 capas requeridas del curso están cubiertas y verificadas.

---

## Cómo levantar el proyecto

Solo necesitás Docker corriendo (en Windows, Docker Desktop con la integración de WSL2 activada).

```bash
# 1. Clonar el repo y entrar a la carpeta
git clone https://github.com/rjruiz-dev/invertranca-ai.git
cd invertranca-ai

# 2. Copiar y completar las variables de entorno
cp .env.example .env
# Editá .env y completá al menos OPENAI_API_KEY

# 3. Levantar los servicios
docker compose up -d --build

# 4. Verificar que todo esté sano
curl http://localhost:8000/health
# Esperado: {"status":"ok",...}   ("degraded" si ChromaDB todavía está arrancando)
```

**Y ahora abrí la interfaz:** **http://localhost:8501**

Ahí es donde vas a conversar con el asistente. Si no sabés por dónde empezar, escribí `/temas`.

| También disponible | Dónde |
|---|---|
| Documentación interactiva de la API | http://localhost:8000/docs |
| Trazas de Arize Phoenix | http://localhost:6006 |

Para bajar los servicios:

```bash
docker compose down
```

> **Nota:** la primera vez descarga modelos de HuggingFace y construye las imágenes, así que puede tardar varios minutos.

---

## No tenés documentos cargados: empezá por acá

El asistente responde sobre los PDFs que vos le cargues. Los que usó su autor son material pago de un curso de inversiones, así que **no viajan en el repo**: `data/pdfs/`, `data/raw/`, `data/uploads/`, la base SQLite y ChromaDB están todos en `.gitignore`. Si clonás este proyecto, no recibís ningún PDF ni ninguna cartera.

Para que puedas probarlo igual, el repo incluye **fixtures 100% sintéticos** (inventados, no derivados del material real) y un comando único que los carga:

```bash
python3 scripts/demo.py
```

Hace tres pasos, en orden:

1. **Ingesta** los PDFs sintéticos de `tests/fixtures/pdfs/` en ChromaDB, usando el mismo pipeline real de ingestión.
2. **Carga** un escenario de cartera desde `tests/fixtures/Cuenta_Corriente_Demo.xlsx` e imprime el análisis de asignación y concentración.
3. **Corre un smoke test** contra el pipeline. Si tenés `OPENAI_API_KEY` configurada usa el agente completo; si no, cae automáticamente a búsqueda vectorial directa, que no necesita LLM. En ningún caso tira un traceback.

Hay tres escenarios de cartera, cada uno pensado para mostrar un comportamiento distinto:

| Escenario | Qué muestra |
|---|---|
| `mixta` *(default)* | Bonos ARS concentrados + pierna en USD. Dispara alerta de concentración y ejercita el camino multi-moneda. |
| `bonos` | Concentración fuerte en bonos ARS (~93% en TX28/GD41/S17A6). |
| `cedears` | Sobreexposición a CEDEARs (~99% en AAPL/MSFT/NVDA/GOOGL/MELI). |

```bash
python3 scripts/demo.py --scenario cedears
python3 scripts/demo.py --skip-ingest --smoke-query "¿Qué es un CEDEAR?"
python3 scripts/demo.py --vector-only          # fuerza el smoke test sin LLM
```

> **⚠️ Si ya tenés datos cargados**, el demo **reemplaza tu cartera** y mezcla los PDFs de ejemplo con los tuyos: comparte la colección de ChromaDB y la base SQLite con la app. Por eso se niega a correr sobre datos existentes hasta que pases `--force`, y en ese caso hace un backup antes de escribir. Para revertir la ingesta de los fixtures: `python3 scripts/demo.py --cleanup`. El detalle está en [`docs/demo.md`](docs/demo.md).
>
> En un clon nuevo nada de esto se activa: no hay datos que perder y el demo corre de una.

---

## Ya tenés tus PDFs y tu cartera: probalo con tus datos

### 1. Pregunta educativa con RAG

```bash
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"¿Qué es una caución?","thread_id":"test-1","user_id":"demo"}'
```

Debería responder con una explicación y citas de tus documentos.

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

### 5. Ver qué temas podés preguntar

Si no sabés qué preguntar, la interfaz tiene el comando **`/temas`**: abrí `http://localhost:8501`, escribí `/temas` y te muestra los temas disponibles agrupados por sección, como botones. Tocás uno y la consulta se envía sola.

La lista no está escrita en ningún lado: se deriva de lo que realmente hay ingestado en ChromaDB, agrupado por la carpeta de origen de cada PDF. Si ingestás tus propios PDFs en subcarpetas, tus propias categorías aparecen solas.

El mismo dato está disponible por API:

```bash
curl -s http://localhost:8000/library/topics
```

> Si estás ingestando PDFs en ese momento, esperá a que termine antes de pedir los temas: vas a ver solo lo que ya se indexó.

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
| `PHOENIX_ENABLED` | No | Trazas hacia Arize Phoenix; default `true`. Ponelo en `false` para no instrumentar. |
| `PHOENIX_HOST` | No | Host del collector; default `localhost`. Docker Compose lo apunta al servicio `phoenix` automáticamente. |
| `PHOENIX_PORT` | No | Puerto de Phoenix; default `6006`. |
| `GEMINI_API_KEY` | No* | Para embeddings vía Gemini; si no, usa HuggingFace local. |
| `HF_EMBEDDING_MODEL` | No | Modelo local de embeddings; default multilingüe. **Debe serlo**: con un modelo solo-inglés, la búsqueda sobre documentos en español devuelve fragmentos sin relación. Cambiarlo obliga a re-ingestar. |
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
- **Health check**: `GET /health` comprueba que SQLite y ChromaDB estén alcanzables, y reporta si LangSmith y Arize Phoenix están configurados. Si algo falla el estado baja a `"degraded"`, pero la API sigue respondiendo con HTTP 200.
- **Trazas en LangSmith**: si configurás `LANGSMITH_API_KEY`, cada invocación del grafo genera una traza con `thread_id`, intent, herramientas usadas, tiempo de respuesta, tokens y `run_id`. Sin la key no pasa nada — ni errores ni warnings.
- **Trazas en Arize Phoenix**: activas por default. Phoenix corre como su propio contenedor (`invertranca-phoenix`) y la API le exporta las trazas por OTLP, instrumentando LangChain/LangGraph automáticamente y agregando spans propios en los nodos del agente. La UI queda en `http://localhost:6006`.
- **Audit log**: cada ejecución escribe una línea JSON en `data/audit/invertranca-ai-{fecha}.jsonl` con los nodos visitados, las herramientas usadas, el resultado de la puerta de evidencia y los errores si los hubo. Rota a diario y borra solo lo que supera los 30 días.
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

Además, cada ejecución del grafo deja una traza en LangSmith (si está configurado), una traza en Arize Phoenix (activo por default) y un registro en `data/audit/invertranca-ai-{fecha}.jsonl`.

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

## Los módulos, y cómo ejecutar cada uno

Cada carpeta es un módulo independiente. Todos corren juntos con `docker compose up`, pero cada uno se puede ejercitar por separado — útil para entender qué hace, o para depurarlo sin levantar el resto.

Los comandos de abajo asumen el stack levantado. Antepuestos con `docker exec invertranca-api` corren dentro del contenedor; sin eso, necesitás las dependencias instaladas localmente.

| Módulo | Qué resuelve | Cómo ejecutarlo por separado |
|---|---|---|
| **`retrieval/`** | Carga de PDFs, chunking, embeddings y búsqueda vectorial sobre ChromaDB | `python3 scripts/ingest_pdfs.py <dir> --verify "¿Qué es una caución?"` — ingesta y busca en un solo paso |
| **`ranking/`** | Re-ranker que reordena los fragmentos recuperados y se queda con los mejores | `pytest tests/test_rag_pipeline.py -k Reranker` — ejercita `rerank(query, candidates, top_k)` |
| **`orquestacion/`** | Lógica de dominio que el agente orquesta: escenarios técnicos (alcista/base/bajista) y whitelist de CEDEARs | `pytest tests/test_scenarios.py` · en vivo: preguntá "Analizá META en diario" |
| **`agente/`** | Agente cíclico LangGraph: 7 nodos, routing por intención, puerta de evidencia | `curl -s -X POST localhost:8000/chat -H "Content-Type: application/json" -d '{"message":"¿Qué es una caución?","thread_id":"t1","user_id":"demo"}'` · `pytest tests/test_agent.py` |
| **`adaptadores_mcp/`** | 11 herramientas financieras bajo protocolo MCP, con validación de esquemas y RBAC | Servidor **in-process**, no un proceso aparte: `python3 -c "from adaptadores_mcp.mcp_server import list_tools; print([t['name'] for t in list_tools()])"` lista las herramientas; `call_tool(nombre, args)` ejecuta una · `pytest tests/test_mcp_core.py tests/test_mcp_portfolio.py` |
| **`observabilidad/`** | Trazas (LangSmith y Arize Phoenix), audit log y métricas | `curl localhost:8000/metrics` · trazas en `http://localhost:6006` · `pytest tests/test_observability.py` |
| **`despliegue/`** | Dockerfiles, Compose, manifiestos de Kubernetes y Cloud Run | `docker compose up -d` · `kubectl apply -f despliegue/kubernetes/` · ver [`despliegue/README.md`](despliegue/README.md) |
| **`portfolio/`** | Parser del Excel de Bullmarket y análisis de concentración | `curl -X POST localhost:8000/portfolio/upload -F "file=@cartera.xlsx" -F "user_id=demo"` |
| **`api/`** | FastAPI: `/chat`, `/health`, `/metrics`, `/portfolio/upload`, `/library/topics` | `uvicorn api.main:app --reload` · documentación viva en `/docs` |
| **`ui/`** | Interfaz conversacional en Chainlit | `chainlit run ui/app.py --port 8501` |

El resto son soporte: `config/` (configuración y logging), `data/` (SQLite y ChromaDB, excluido de git), `scripts/` (ingesta y bootstrap del demo) y `tests/` (suite + fixtures sintéticos).

Para correr todo junto: `pytest` (421 tests, ~35 s, sin llamadas a servicios externos).

### Dos precisiones sobre la arquitectura

**Quién orquesta.** La coordinación entre el LLM y las herramientas vive en
`agente/`, no en `orquestacion/`. El grafo de LangGraph encadena
`retrieve → tool_executor → generate → evidence_gate`, y es ahí donde se
invocan las herramientas MCP y el modelo. `orquestacion/` guarda la lógica
de dominio que ese grafo consume — escenarios técnicos y el universo de
CEDEARs. El proyecto usa LangChain como base (`langchain-core`,
`langchain-chroma`, `langgraph`) pero no construye cadenas LCEL: el flujo
es un grafo de estados, que es lo que un agente cíclico necesita.

**Qué tan MCP es el MCP.** `adaptadores_mcp/` implementa el patrón del
Model Context Protocol —descubrimiento por JSON Schema (`list_tools`),
despacho validado (`call_tool`), contrato uniforme `{ok, data, error, meta}`
y control de acceso— como un **servidor en proceso**. No expone JSON-RPC ni
transporte stdio/SSE, así que un cliente MCP externo no puede conectarse
hoy: las herramientas se consumen desde el mismo proceso. Ese límite es
deliberado para el alcance del MVP, y la capa está aislada detrás de
`list_tools`/`call_tool` justamente para que exponerla por JSON-RPC sea
agregar un transporte, no reescribir las herramientas.

---

## Documentación del proyecto

- [`docs/arquitectura.md`](docs/arquitectura.md) — decisiones arquitectónicas, diagramas y flujos (documentación interna para desarrolladores).
- [`docs/entrega.md`](docs/entrega.md) — checklist de entrega y estado de cada capa del curso.
- [`docs/demo.md`](docs/demo.md) — el bootstrap de demo en detalle: sus guardas, los backups y cómo revertir la ingesta.
- [`docs/guia-personal.md`](docs/guia-personal.md) — guía de estudio con conceptos, errores resueltos y decisiones tomadas.

---

## Pendientes conocidos

- Ninguno crítico. La subida de cartera es idempotente por usuario.
- El demo y la app comparten colección de ChromaDB y base SQLite: no hay un entorno demo aislado. Está cubierto con guardas explícitas (`scripts/demo.py` se niega a correr sobre datos existentes, hace backup con `--force` y revierte con `--cleanup`), pero si algún día el proyecto pasa a ser multi-usuario, conviene separar los entornos de verdad.
- **Un solo usuario y sin autenticación.** Todo pertenece a `user_id="demo"` y ningún endpoint valida identidad, así que el sistema está pensado para correr local. Antes de exponerlo en internet hace falta autenticación real — ver la advertencia en [`despliegue/serverless/cloud-run/README.md`](despliegue/serverless/cloud-run/README.md).
- **Las consultas de una sola palabra recuperan peor.** Preguntar `caución` a secas suele no encontrar el documento, mientras que `¿Qué es una caución?` o `explicame cauciones bursátiles` sí. La búsqueda es semántica: una pregunta completa le da mucho más contexto que un término aislado. Los botones de la interfaz ya arman la pregunta por vos.

---

## Un aviso sobre los datos

Los precios de CEDEARs y activos de EE.UU. vienen de **yfinance**. Los datos de instrumentos argentinos (bonos, LECAPs, tipo de cambio CCL, inflación) se manejan con archivos estáticos o valores que vos mismo podés cargar. No esperes cotizaciones en tiempo real: este asistente piensa en semanas y meses, no en segundos.
