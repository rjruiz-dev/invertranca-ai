# InverTranca AI

Un asistente de IA para inversores argentinos que no ejecuta órdenes ni promete rendimientos, pero sí ayuda a entender, analizar y pensar mejor las decisiones de inversión.

InverTranca AI combina el material de los cursos de inversiones (tus PDFs) con datos de mercado, análisis de cartera y un agente conversacional. La idea es que puedas preguntarle cosas como:

- "¿Qué es una caución y para qué sirve?"
- "¿Cómo está conformada mi cartera y qué riesgos tiene?"
- "¿Qué escenarios podrían darse con este CEDEAR?"

Y que siempre sepas de dónde sacó la respuesta.

> **Nota importante:** esto es una herramienta educativa y de análisis. No es asesoramiento financiero. No compra, no vende y no predice el futuro.

---

## Estado actual: Phase 6a — LLM Integration + Technical Scenarios

La base, el motor de búsqueda, el agente conversacional y el análisis de cartera ya están firmes. Ahora el sistema genera escenarios técnicos para CEDEARs usando indicadores reales de mercado, y el agente ya habla con un LLM real (OpenCode Go, endpoint OpenAI-compatible) para respuestas más ricas. Podés pedir análisis de cualquier CEDEAR del universo soportado (META, AAPL, TSLA, KO, GGAL y 30+ más).

Lo que funciona hoy:

- **Agente cíclico LangGraph** (`agente/`): máquina de estados con 7 nodos — router, ask_missing, retrieve, tool_executor, generate, evidence_gate y respond.
- **Enrutamiento por intención**: el agente detecta si tu pregunta es educativa, sobre tu cartera, un activo, una alerta, una hipótesis, una comparación o contexto propio. Clasificación por palabras clave, sin usar tokens del LLM. Con fallback opcional al LLM para casos de baja confianza.
- **Integración LLM** (`agente/nodes.py`): el nodo `generate` ahora llama al LLM configurado (OpenCode Go, endpoint OpenAI-compatible) para generar respuestas y escenarios.
- **Seguimiento de datos faltantes**: si el agente necesita un ticker, timeframe o precio objetivo y vos no lo diste, te pregunta antes de ejecutar herramientas.
- **Orquestación de herramientas**: según la intención, el agente llama a las herramientas MCP que corresponden — cotizaciones, indicadores, cartera, alertas, hipótesis o comparación.
- **Puerta de evidencia** (`evidence_gate`): toda respuesta generada pasa por un validador que busca citas del estilo `[source: archivo.pdf, page 3]`. Si no hay evidencia ni disclaimer, se reintenta (máximo 2 veces). Los intents de análisis de activos y cartera pasan la puerta sin requerir citas de PDFs.
- **Persistencia de conversaciones**: cada hilo de chat se guarda en SQLite (`checkpoints`), así podés retomar una conversación exactamente donde la dejaste.
- **Endpoint `/chat`**: FastAPI expone `POST /chat` que recibe `{message, thread_id}` y devuelve la respuesta del agente con la intención detectada, si pasó la puerta de evidencia y cuántos reintentos usó.
- **Escenarios técnicos** (`orquestacion/scenarios.py`): generación de tres escenarios (alcista, base, bajista) para cualquier CEDEAR del universo soportado. Cada escenario incluye tesis, confirmación necesaria, nivel de invalidación, riesgo máximo estimado, objetivo e impacto en cartera. Basado en EMA 20/50/200, RSI 14, MACD y ATR.
- **CEDEAR whitelist** (`orquestacion/cedears.py`): 39 CEDEARs mapeados a sus subyacentes de EE.UU., con nombres de empresa y soporte para tickers alternativos (ej: METC → META). Los tickers fuera del universo muestran un mensaje útil con las opciones disponibles.
- **Servidor MCP interno** (`adaptadores_mcp/mcp_server.py`): 10 herramientas financieras registradas con esquemas JSON para descubrimiento automático.
- **Cotizaciones** (`get_quote`): precio actual de cualquier ticker de EE.UU., con caché en SQLite para no saturar yfinance.
- **Indicadores técnicos** (`calculate_indicators`): EMA 20/50/200, RSI 14, MACD, ATR y volumen, con marcos temporales 1d/1wk/1mo.
- **Cartera** (`get_portfolio`, `calculate_portfolio_allocation`, `analyze_concentration`): consulta de posiciones, asignación por activo/clase/moneda y detección de concentración.
- **Alertas** (`create_alert`): crear alertas de precio con condición (> o <) y precio objetivo. Persistidas en SQLite.
- **Hipótesis** (`create_thesis`, `close_thesis`, `list_theses`): registrar, cerrar y comparar predicciones (bullish/bearish/neutral) contra el resultado real.
- **Comparación** (`compare_instruments`): análisis lado a lado de dos instrumentos con datos de mercado.
- **Subir portfolio** (`POST /portfolio/upload`): aceptás un Excel de Bullmarket o CSV y el sistema parsea las operaciones, valida las columnas esperadas, y las guarda con precisión Decimal en SQLite.
- **Parser de Bullmarket** (`portfolio/parser.py`): mapea las 10 columnas del formato estándar de Bullmarket al esquema de `operaciones`. Soporta 12 tipos de operación.
- **Clasificador de activos**: cataloga 60+ especies entre CEDEARs, acciones argentinas, bonos soberanos/provinciales y FCIs.
- **Validación Pydantic** en todas las herramientas: los inputs se validan antes de ejecutar.
- **RBAC demo**: todas las herramientas requieren `user_id="demo"`.
- **220 tests** (39 nuevos en Phase 6a) cubriendo el universo CEDEAR, generación de escenarios, detección de tendencias, momentum, y todos los flujos previos intactos.
- **FastAPI** con `/health`, `/portfolio/upload` y `/chat`, **SQLite** con esquema completo, **ChromaDB** con búsqueda vectorial, **pipeline RAG** con embeddings y re-rank.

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
| PR 6b | Chainlit UI + Docker | ⬜ Pendiente — interfaz Chainlit, docker-compose UI service |
| PR 7 | Observability | ⬜ Pendiente — LangSmith, métricas |
| PR 8 | Deployment | ⬜ Pendiente — Docker, K8s, docs |

---

## Un aviso sobre los datos

Los precios de CEDEARs y activos de EE.UU. vienen de **yfinance**. Los datos de instrumentos argentinos (bonos, LECAPs, tipo de cambio CCL, inflación) se manejan con archivos estáticos o valores que vos mismo podés cargar. No esperes cotizaciones en tiempo real: este asistente piensa en semanas y meses, no en segundos.
