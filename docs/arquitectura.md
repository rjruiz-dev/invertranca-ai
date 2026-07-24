# Arquitectura de InverTranca AI

Este documento explica cómo se conectan las partes del sistema. Está pensado para que cualquier persona —incluido yo dentro de un mes— pueda entender de un vistazo qué hace cada componente y cómo fluye la información.

> **Recordatorio:** InverTranca AI es una herramienta educativa y de análisis. No ejecuta órdenes ni promete rendimientos.

---

## 1. Contexto del sistema

Este diagrama muestra quién usa el sistema y con qué se relaciona.

```mermaid
flowchart LR
    User[Inversor argentino] --> App[InverTranca AI]
    App --> PDFs[PDFs del curso de inversiones]
    App --> Excel[Excel de operaciones Bullmarket]
    App --> Market[yfinance]
    App --> LLM[Gemini / HuggingFace]
    App --> Observability[LangSmith / Arize]
```

**En palabras simples:** el usuario habla con el asistente. El asistente consulta los PDFs del curso, datos de mercado, la cartera del usuario y un modelo de lenguaje. Todo queda registrado en LangSmith y, opcionalmente, en Arize Phoenix para poder auditarlo después.

---

## 2. Contenedores del sistema

Acá se ve qué piezas de software componen InverTranca AI y cómo se comunican entre sí.

```mermaid
flowchart TD
    subgraph "Interfaz"
        UI[Chainlit UI]
    end

    subgraph "Backend"
        API[FastAPI]
        Agent[LangGraph Agent]
        RAG[Retrieval + Ranking]
        MCP[MCP Server]
        Metrics[Metrics / Observabilidad]
        Config[Config + Logging]
    end

    subgraph "Almacenamiento"
        Chroma[ChromaDB]
        SQLite[(SQLite)]
    end

    subgraph "Externo"
        yfinance[yfinance]
        Gemini[Gemini API]
        HuggingFace[HuggingFace]
        LangSmith[LangSmith]
        Arize[Arize Phoenix]
    end

    UI --> API
    API --> Agent
    Agent --> RAG
    Agent --> MCP
    RAG --> Chroma
    MCP --> yfinance
    MCP --> SQLite
    Agent --> Gemini
    Agent --> HuggingFace
    Agent --> LangSmith
    Agent --> Arize
    API --> Metrics
    Metrics --> SQLite
    API --> Config
```

**Cada bloque en una oración:**

- **Chainlit UI:** el chat donde el usuario escribe y recibe respuestas.
- **FastAPI:** la API que recibe los mensajes del chat y los deriva al agente.
- **LangGraph Agent:** el cerebro que decide qué herramienta usar y cuándo.
- **Retrieval + Ranking:** busca en los PDFs vectorizados y reordena por relevancia.
- **MCP Server:** herramientas financieras propias (precios, indicadores, cartera, alertas, hipótesis).
- **ChromaDB:** base de datos vectorial con los fragmentos de los PDFs.
- **SQLite:** base de datos relacional para cartera, alertas, hipótesis y auditoría.
- **yfinance:** fuente de precios e indicadores para CEDEARs y activos de EE.UU.
- **Gemini / HuggingFace:** modelos de lenguaje para generar respuestas.
- **LangSmith / Arize Phoenix:** trazas y métricas de cada ejecución. Arize está deshabilitado por default (`PHOENIX_ENABLED=false`).
- **Metrics / Observabilidad:** contadores de uso, latencia, tokens, costo y tasa de alucinación, servidos por `GET /metrics`.

---

## 3. Flujo de una pregunta educativa

Este es el camino que recorre una consulta del tipo *"¿Qué es una caución?"*.

```mermaid
sequenceDiagram
    actor User as Usuario
    participant UI as Chainlit
    participant API as FastAPI
    participant Agent as LangGraph
    participant RAG as Retrieval + Ranking
    participant Chroma as ChromaDB
    participant LLM as Gemini / HF
    participant LS as LangSmith
    participant AZ as Arize Phoenix

    User->>UI: "¿Qué es una caución?"
    UI->>API: POST /chat
    API->>Agent: route(message)
    Agent->>Agent: Detecta intención educativa
    Agent->>RAG: retrieve("caución")
    RAG->>Chroma: similarity_search
    Chroma-->>RAG: top 10 chunks
    RAG->>RAG: rerank top 3
    RAG-->>Agent: chunks con metadata
    Agent->>LLM: generate answer + chunks + prompt
    LLM-->>Agent: respuesta con citas
    Agent->>LS: trace completo
    Agent-->>AZ: spans (si PHOENIX_ENABLED=true)
    Agent-->>API: respuesta + fuentes
    API-->>UI: respuesta formateada
    UI-->>User: explicación + fragmentos del PDF
```

**Qué muestra:** el agente no inventa la respuesta. Va a buscar los fragmentos más relevantes de los PDFs, los reordena y se los pasa al modelo para que genere una respuesta con citas.

---

## 4. Flujo de análisis de cartera

Este es el camino para *"Analizá los riesgos de mi cartera"*.

```mermaid
sequenceDiagram
    actor User as Usuario
    participant UI as Chainlit
    participant API as FastAPI
    participant Agent as LangGraph
    participant MCP as MCP Server
    participant Parser as Portfolio Parser
    participant DB as SQLite
    participant LLM as Gemini / HF

    User->>UI: Sube Excel de Bullmarket
    UI->>API: POST /portfolio/upload
    API->>Parser: parse_excel(file)
    Parser->>DB: guarda operaciones
    DB-->>Parser: OK
    Parser-->>API: resumen de operaciones
    API-->>UI: "Cartera cargada"

    User->>UI: "¿Qué riesgos tiene mi cartera?"
    UI->>API: POST /chat
    API->>Agent: route(message)
    Agent->>Agent: Detecta intención de cartera
    Agent->>MCP: analyze_portfolio()
    MCP->>DB: lee operaciones
    DB-->>MCP: posiciones
    MCP->>MCP: calcula concentración, exposición, P&L
    MCP-->>Agent: métricas agregadas
    Agent->>LLM: genera respuesta interpretativa
    LLM-->>Agent: análisis con advertencias
    Agent-->>API: respuesta + tarjetas
    API-->>UI: vista de cartera + riesgos
    UI-->>User: concentración por moneda, sector, activo
```

**Qué muestra:** el Excel no se manda crudo al modelo. Primero se parsea, se guarda en SQLite y se calculan métricas agregadas. Solo esos números resumidos viajan al LLM.

---

## 5. Máquina de estados del agente

LangGraph modela al agente como un grafo de estados. Cada nodo es una decisión o acción.

```mermaid
stateDiagram-v2
    [*] --> Router
    Router --> AskData: Faltan datos críticos
    AskData --> Router: Usuario responde
    Router --> RAG: Intención educativa
    Router --> MCP: Intención de cartera / activo / alerta
    Router --> Thesis: Guardar hipótesis
    Router --> Compare: Comparar instrumentos

    RAG --> EvidenceGate
    MCP --> EvidenceGate
    Thesis --> EvidenceGate
    Compare --> EvidenceGate

    EvidenceGate --> Answer: Evidencia suficiente
    EvidenceGate --> AskData: Faltan datos
    EvidenceGate --> Fallback: Sin evidencia

    Answer --> [*]
    Fallback --> [*]
```

**Estados clave:**

- **Router:** decide qué tipo de consulta es.
- **AskData:** si falta información, el agente pregunta antes de seguir.
- **RAG / MCP / Thesis / Compare:** ejecutan la herramienta correspondiente.
- **EvidenceGate:** verifica que la respuesta tenga evidencia suficiente antes de entregarla.
- **Fallback:** si no hay evidencia, el agente responde *"no tengo información suficiente"* en lugar de inventar.

> **Nota sobre el bug de routing corregido:** la frase `"diferencia entre"` estaba en las palabras clave de la intención `educativa`, lo que generaba un empate con la intención `comparacion`. Se la quitó de `educativa` en `agente/nodes.py`; ahora el router clasifica correctamente las comparaciones y los 302 tests pasan.

---

## 6. Flujo de datos para análisis de un activo

Este es el camino para *"Analizá META en diario"*.

```mermaid
sequenceDiagram
    actor User as Usuario
    participant UI as Chainlit
    participant API as FastAPI
    participant Agent as LangGraph
    participant MCP as MCP Server
    participant yf as yfinance
    participant RAG as Retrieval + Ranking
    participant LLM as Gemini / HF

    User->>UI: "Analizá META en diario"
    UI->>API: POST /chat
    API->>Agent: route(message)
    Agent->>Agent: Detecta intención de activo
    Agent->>MCP: get_quote(META) + calculate_indicators(META)
    MCP->>yf: precios e indicadores
    yf-->>MCP: OHLCV + EMA/RSI/MACD
    MCP-->>Agent: datos técnicos
    Agent->>RAG: retrieve("análisis técnico CEDEAR")
    RAG-->>Agent: metodología del curso
    Agent->>LLM: genera escenarios
    LLM-->>Agent: alcista / lateral / bajista + niveles
    Agent-->>API: respuesta con escenarios
    API-->>UI: tarjetas de escenario
    UI-->>User: escenarios + invalidaciones + disclaimer
```

**Qué muestra:** el agente combina datos de mercado con la metodología de los PDFs para generar escenarios condicionales, nunca una recomendación de compra/venta.

---

## 7. Observabilidad y métricas

El sistema expone tres mecanismos de observabilidad complementarios:

1. **LangSmith:** trazas completas de cada ejecución del grafo.
2. **Arize Phoenix:** trazas y spans adicionales, con UI local en `http://localhost:6006`. Se habilita con `PHOENIX_ENABLED=true`; por default está apagado.
3. **`GET /metrics`:** métricas operativas calculadas en memoria.

Métricas disponibles:

| Métrica | Fuente de datos |
|---|---|
| `total_requests` | Contador de invocaciones a `/chat` |
| `avg_response_time_ms` | Tiempo de respuesta acumulado |
| `p95_response_time_ms` | Percentil 95 de las latencias recientes |
| `requests_by_intent` | Intención detectada por el router |
| `evidence_gate_failures` | Rechazos del evidence gate |
| `tool_call_errors` | Herramientas MCP que devolvieron error |
| `hallucination_rate` | `evidence_gate_failures / total_requests` |
| `total_tokens` | Tokens consumidos por el LLM |
| `avg_tokens_per_request` | Promedio de tokens por consulta |
| `total_cost` | Costo estimado acumulado |
| `avg_cost_per_request` | Promedio de costo por consulta |

**Flujo de los datos de tokens y costo:**

1. `_call_llm` en `agente/nodes.py` recibe del proveedor el uso real de tokens.
2. Ese valor se guarda en `AgentState` (`token_usage`) y se propaga a LangSmith.
3. Al finalizar la ejecución, `record_request` en `observabilidad/metrics.py` incrementa `total_tokens` y calcula el costo con `LLM_COST_PER_1M_TOKENS` definido en `config/settings.py`.
4. `GET /metrics` devuelve el snapshot actual.

---

## 8. Despliegue

El proyecto soporta tres opciones de despliegue:

- **Docker Compose** (local / dev): un único `docker compose up` levanta API, UI y ChromaDB.
- **Kubernetes** (demo / educativo): manifiestos en `despliegue/kubernetes/` con PVCs para persistir SQLite, archivos subidos y ChromaDB.
- **Google Cloud Run** (serverless): manifiestos en `despliegue/serverless/cloud-run/` para contenedores FastAPI y Chainlit, usando un ChromaDB hospedado externamente.

### Docker Compose

Cómo corre el sistema en un entorno local con Docker Desktop + WSL2.

```mermaid
flowchart LR
    subgraph "Docker Desktop / WSL2"
        subgraph "Docker Compose"
            API[api container FastAPI + Chainlit]
            Chroma[chromadb container]
            SQLite[(SQLite volume)]
        end
    end

    User[Usuario en navegador] --> API
    API --> Chroma
    API --> SQLite
    API --> yfinance[yfinance]
    API --> Gemini[Gemini API]
    API --> LangSmith[LangSmith]
```

### Kubernetes

Los manifiestos incluyen tres PersistentVolumeClaims en `despliegue/kubernetes/pvc-data.yaml`, `despliegue/kubernetes/pvc-storage.yaml` y `despliegue/kubernetes/pvc-chroma.yaml`:

- `invertranca-data-pvc` (5Gi) — SQLite y PDFs.
- `invertranca-storage-pvc` (5Gi) — audit logs y archivos subidos.
- `invertranca-chroma-pvc` (10Gi) — datos vectoriales de ChromaDB.

Ver `despliegue/README.md` para el orden de aplicación de namespace, configmap, secret, PVCs y deployments.

### Cloud Run serverless

Se eligió Google Cloud Run sobre AWS Lambda porque:

- FastAPI y Chainlit corren naturalmente en contenedores.
- Cloud Run soporta timeouts más largos (hasta 5 minutos en la configuración actual).
- No requiere adaptadores ni reescribir handlers para el modelo serverless de Lambda.
- Escalado automático a cero y costo por request.

El detalle de build, secrets y deploy está en `despliegue/serverless/cloud-run/README.md`.

---

## 9. Control de tokens y costos

Para que el uso de LLM no se vaya de las manos, el sistema aplica estas reglas:

| Capa | Regla |
|---|---|
| RAG | Solo los top 3 chunks reordenados van al LLM. |
| Historial | Se conservan solo las últimas 5 interacciones. |
| Cartera | Se envían métricas agregadas, no las 269 filas del Excel. |
| Contexto manual | Se limita a 2000 caracteres. |
| Modelo | Gemini primario; HuggingFace fallback local. |
| Costo | `LLM_COST_PER_1M_TOKENS` en `config/settings.py` estima el costo en `/metrics`. |
| Límites | `MAX_TOKENS`, `MAX_HISTORY_MESSAGES`, `RERANK_TOP_K` en `config/settings.py`. |

---

## 10. ¿Qué no hace el sistema?

Algunas cosas que InverTranca AI **no** hace, por diseño:

- No ejecuta compras ni ventas.
- No promete rendimientos.
- No consulta noticias en tiempo real.
- No valida si una noticia es cierta.
- No recomienda instrumentos específicos como consejo personalizado.

Si el usuario pide algo de esto, el agente lo reformula como análisis educativo o escenario condicional.
