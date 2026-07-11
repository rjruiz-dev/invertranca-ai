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
    App --> Observability[LangSmith]
```

**En palabras simples:** el usuario habla con el asistente. El asistente consulta los PDFs del curso, datos de mercado, la cartera del usuario y un modelo de lenguaje. Todo queda registrado en LangSmith para poder auditarlo después.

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
- **LangSmith:** trazas y métricas de cada ejecución.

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

## 7. Despliegue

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

**En producción educativa** (entregable del curso), también se incluyen manifiestos básicos de Kubernetes en `despliegue/kubernetes/`.

---

## 8. Control de tokens y costos

Para que el uso de LLM no se vaya de las manos, el sistema aplica estas reglas:

| Capa | Regla |
|---|---|
| RAG | Solo los top 3 chunks reordenados van al LLM. |
| Historial | Se conservan solo las últimas 5 interacciones. |
| Cartera | Se envían métricas agregadas, no las 269 filas del Excel. |
| Contexto manual | Se limita a 2000 caracteres. |
| Modelo | Gemini primario; HuggingFace fallback local. |
| Límites | `MAX_TOKENS`, `MAX_HISTORY_MESSAGES`, `RERANK_TOP_K` en `config/settings.py`. |

---

## 9. ¿Qué no hace el sistema?

Algunas cosas que InverTranca AI **no** hace, por diseño:

- No ejecuta compras ni ventas.
- No promete rendimientos.
- No consulta noticias en tiempo real.
- No valida si una noticia es cierta.
- No recomienda instrumentos específicos como consejo personalizado.

Si el usuario pide algo de esto, el agente lo reformula como análisis educativo o escenario condicional.
