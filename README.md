# InverTranca AI

Un asistente de IA para inversores argentinos que no ejecuta órdenes ni promete rendimientos, pero sí ayuda a entender, analizar y pensar mejor las decisiones de inversión.

InverTranca AI combina el material de los cursos de inversiones (tus PDFs) con datos de mercado, análisis de cartera y un agente conversacional. La idea es que puedas preguntarle cosas como:

- "¿Qué es una caución y para qué sirve?"
- "¿Cómo está conformada mi cartera y qué riesgos tiene?"
- "¿Qué escenarios podrían darse con este CEDEAR?"

Y que siempre sepas de dónde sacó la respuesta.

> **Nota importante:** esto es una herramienta educativa y de análisis. No es asesoramiento financiero. No compra, no vende y no predice el futuro.

---

## Estado actual: Phase 2 — RAG Pipeline

El esqueleto de Phase 1 ya está firme. Ahora sumamos el motor de búsqueda sobre tus PDFs: el sistema ya puede leer, trocear, vectorizar y buscar en los materiales del curso. Es como tener un buscador interno que entiende las preguntas en español sobre inversiones.

Lo que funciona hoy:

- **FastAPI** con `/health` chequeando que todo levante bien.
- **SQLite** con el esquema completo de carteras, alertas, hipótesis y auditoría.
- **ChromaDB** como motor de búsqueda vectorial, listo para consultas semánticas.
- **Pipeline de ingestión** (`scripts/ingest_pdfs.py`): cargá tus PDFs del curso y quedan indexados con metadatos de fuente y página.
- **Embeddings** con Gemini como motor principal y HuggingFace como respaldo local por si no tenés conectividad.
- **Re-rank** con cross-encoder (`ms-marco-MiniLM-L-6-v2`) para que las respuestas traigan los fragmentos más relevantes arriba de todo.
- **Script verificador**: después de ingestar, podés tirar una consulta de prueba (`--verify`) y ver qué documentos recupera.

Nada de esto necesita API key de Gemini para funcionar (el fallback de HuggingFace funciona offline).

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
| PR 2 | RAG Pipeline | ✅ Completado — ingestión PDF, embeddings, búsqueda, re-rank |
| PR 3 | MCP Tools | ⬜ Pendiente — precios, indicadores, cartera, alertas |
| PR 4 | Portfolio Analysis | ⬜ Pendiente — subir Excel, concentración |
| PR 5 | Cyclic Agent | ⬜ Pendiente — router de intenciones, agente |
| PR 6 | Scenarios + UI | ⬜ Pendiente — escenarios técnicos, Chainlit |
| PR 7 | Observability | ⬜ Pendiente — LangSmith, métricas |
| PR 8 | Deployment | ⬜ Pendiente — Docker, K8s, docs |

---

## Un aviso sobre los datos

Los precios de CEDEARs y activos de EE.UU. vienen de **yfinance**. Los datos de instrumentos argentinos (bonos, LECAPs, tipo de cambio CCL, inflación) se manejan con archivos estáticos o valores que vos mismo podés cargar. No esperes cotizaciones en tiempo real: este asistente piensa en semanas y meses, no en segundos.
