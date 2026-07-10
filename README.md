# InverTranca AI

Un asistente de IA para inversores argentinos que no ejecuta órdenes ni promete rendimientos, pero sí ayuda a entender, analizar y pensar mejor las decisiones de inversión.

InverTranca AI combina el material de los cursos de inversiones (tus PDFs) con datos de mercado, análisis de cartera y un agente conversacional. La idea es que puedas preguntarle cosas como:

- "¿Qué es una caución y para qué sirve?"
- "¿Cómo está conformada mi cartera y qué riesgos tiene?"
- "¿Qué escenarios podrían darse con este CEDEAR?"

Y que siempre sepas de dónde sacó la respuesta.

> **Nota importante:** esto es una herramienta educativa y de análisis. No es asesoramiento financiero. No compra, no vende y no predice el futuro.

---

## Estado actual: Phase 3 — MCP Financial Tools

La base y el motor de búsqueda ya están firmes. Ahora el sistema ya sabe hablar de finanzas: puede consultar precios de mercado, calcular indicadores técnicos, analizar carteras y gestionar alertas e hipótesis de inversión. Todo validado con Pydantic y con control de acceso básico (RBAC demo).

Lo que funciona hoy:

- **Servidor MCP interno** (`adaptadores_mcp/mcp_server.py`): 10 herramientas financieras registradas con esquemas JSON para descubrimiento automático.
- **Cotizaciones** (`get_quote`): precio actual de cualquier ticker de EE.UU., con caché en SQLite para no saturar yfinance.
- **Indicadores técnicos** (`calculate_indicators`): EMA 20/50/200, RSI 14, MACD, ATR y volumen, con marcos temporales 1d/1wk/1mo.
- **Cartera** (`get_portfolio`, `calculate_portfolio_allocation`, `analyze_concentration`): consulta de posiciones, asignación por activo/clase/moneda y detección de concentración.
- **Alertas** (`create_alert`): crear alertas de precio con condición (> o <) y precio objetivo. Persistidas en SQLite.
- **Hipótesis** (`create_thesis`, `close_thesis`, `list_theses`): registrar, cerrar y comparar predicciones (bullish/bearish/neutral) contra el resultado real.
- **Comparación** (`compare_instruments`): análisis lado a lado de dos instrumentos con datos de mercado.
- **Validación Pydantic** en todas las herramientas: los inputs se validan antes de ejecutar. Errores estructurados.
- **RBAC demo**: todas las herramientas requieren `user_id="demo"`; cualquier otro valor es rechazado.
- **48 tests unitarios** que cubren registro de herramientas, RBAC, validación, lógica de caché, indicadores, cartera, alertas, hipótesis y comparación.
- **FastAPI** con `/health`, **SQLite** con esquema completo, **ChromaDB** con búsqueda vectorial, **pipeline RAG** con embeddings y re-rank.

La caché de cotizaciones evita llamadas repetidas a yfinance, y todas las herramientas devuelven un contrato uniforme: `{ok, data, error, meta}`.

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
| PR 3a | MCP Core Tools | ✅ Completado — 2 herramientas (quotes, indicators), validación Pydantic, 22 tests |
| PR 3b | MCP Portfolio Tools | ✅ Completado — portfolio, alerts, thesis, comparison, 28 tests adicionales |
| PR 4 | Portfolio Analysis | ⬜ Pendiente — subir Excel, concentración |
| PR 5 | Cyclic Agent | ⬜ Pendiente — router de intenciones, agente |
| PR 6 | Scenarios + UI | ⬜ Pendiente — escenarios técnicos, Chainlit |
| PR 7 | Observability | ⬜ Pendiente — LangSmith, métricas |
| PR 8 | Deployment | ⬜ Pendiente — Docker, K8s, docs |

---

## Un aviso sobre los datos

Los precios de CEDEARs y activos de EE.UU. vienen de **yfinance**. Los datos de instrumentos argentinos (bonos, LECAPs, tipo de cambio CCL, inflación) se manejan con archivos estáticos o valores que vos mismo podés cargar. No esperes cotizaciones en tiempo real: este asistente piensa en semanas y meses, no en segundos.
