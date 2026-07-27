"""Punto de entrada de la aplicación FastAPI para InverTranca AI.

La Fase 1 entrega el endpoint /health y el bootstrap de la base de datos.
La Fase 4 agrega el endpoint de subida de cartera.
La Fase 5 agrega el endpoint /chat del agente.
La Fase 7 agrega trazas de LangSmith, auditoría de logs, /metrics y
/health enriquecido (alcance de SQLite + ChromaDB).
La Fase 3 del plan "demo completo" agrega /library/topics, que expone
los temas (PDFs) ya ingestados en ChromaDB para que la UI los liste.
"""

import logging
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from api.db import get_connection, init_db
from config.logging_config import setup_logging
from config.settings import settings

setup_logging()
logger = logging.getLogger(__name__)


# ── modelos de request ─────────────────────────────────────────────────────


class ChatRequest(BaseModel):
    """Payload para ``POST /chat``."""

    message: str = Field(..., min_length=1, description="Texto del mensaje del usuario")
    thread_id: str = Field(default="default", description="Identificador del hilo de conversación")


# ── grafo a nivel de módulo (lazy) ──────────────────────────────────────────

_agent_graph: Any = None


def _get_agent():
    """Devuelve (o construye) el singleton del agente LangGraph compilado."""
    global _agent_graph
    if _agent_graph is None:
        from agente import build_graph

        _agent_graph = build_graph()
    return _agent_graph


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Ciclo de vida de startup / shutdown.

    En el startup: inicializa la base de datos SQLite y configura las trazas de LangSmith.
    """
    logger.info("Starting InverTranca AI …")
    init_db()

    # Fase 7: configura trazas de LangSmith (no-op si falta la key)
    try:
        from observabilidad import setup_langsmith

        ls_enabled = setup_langsmith()
        logger.info("LangSmith tracing: %s", "enabled" if ls_enabled else "disabled")
    except Exception as exc:
        logger.warning("LangSmith setup skipped: %s", exc)

    # Fase 7: configura trazas de Arize Phoenix (no-op si está deshabilitado)
    try:
        from observabilidad import setup_arize

        arize_enabled = setup_arize()
        logger.info("Arize Phoenix tracing: %s", "enabled" if arize_enabled else "disabled")
    except Exception as exc:
        logger.warning("Arize Phoenix setup skipped: %s", exc)

    yield
    logger.info("Shutting down InverTranca AI …")


app = FastAPI(
    title="InverTranca AI",
    version="0.1.0",
    lifespan=lifespan,
)


# ── /health (Fase 1 + 7) ───────────────────────────────────────────────────


@app.get("/health")
def health() -> JSONResponse:
    """Endpoint de probe para health checks de Docker Compose y K8s.

    La Fase 7 extiende la simple respuesta ok con verificaciones de alcance
    de SQLite y ChromaDB. Si algún componente falla, el status baja a
    ``"degraded"`` y lista los checks fallidos.
    """
    checks: dict[str, str] = {}
    all_ok = True

    # ── alcance de SQLite ───────────────────────────────────────────────
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1")
        checks["sqlite"] = "ok"
    except Exception as exc:
        checks["sqlite"] = f"error: {exc}"
        all_ok = False

    # ── alcance de ChromaDB ─────────────────────────────────────────────
    try:
        import chromadb

        client = chromadb.HttpClient(
            host=settings.CHROMA_HOST,
            port=settings.CHROMA_PORT,
        )
        client.heartbeat()
        checks["chromadb"] = "ok"
    except Exception as exc:
        checks["chromadb"] = f"error: {exc}"
        all_ok = False

    # ── conectividad de LangSmith (best-effort) ─────────────────────────
    try:
        from observabilidad import is_langsmith_enabled

        if is_langsmith_enabled():
            checks["langsmith"] = "configured"
        else:
            checks["langsmith"] = "disabled"
    except Exception:
        checks["langsmith"] = "unknown"

    # ── Arize Phoenix (best-effort) ─────────────────────────────────────
    try:
        from observabilidad import is_arize_enabled

        if is_arize_enabled():
            checks["arize"] = "configured"
        else:
            checks["arize"] = "disabled"
    except Exception:
        checks["arize"] = "unknown"

    status = "ok" if all_ok else "degraded"
    return JSONResponse(content={"status": status, "checks": checks})


# ── /metrics (Fase 7) ─────────────────────────────────────────────────────


@app.get("/metrics")
def metrics_endpoint() -> JSONResponse:
    """Devuelve una snapshot de las métricas de observabilidad en memoria.

    Los contadores incluyen requests totales, tiempo de respuesta promedio,
    distribución de intenciones, fallos del evidence gate y errores de tool calls.
    """
    from observabilidad import metrics_snapshot

    return JSONResponse(content={"status": "ok", "data": metrics_snapshot()})


# ── redirección a /phoenix UI ───────────────────────────────────────────────


@app.get("/phoenix")
def phoenix_redirect(request: Request) -> RedirectResponse:
    """Redirige a la UI de Arize Phoenix que corre junto a la API."""
    host = request.headers.get("host", "localhost").rsplit(":", 1)[0]
    return RedirectResponse(url=f"http://{host}:{settings.PHOENIX_PORT}")


# ── /library/topics (demo completo — Fase 3) ────────────────────────────────


@app.get("/library/topics")
def library_topics() -> JSONResponse:
    """Devuelve los temas disponibles para preguntar en el curso, agrupados.

    La lista se deriva dinámicamente de los ``source`` distintos ya
    ingestados en ChromaDB, agrupados por su carpeta de origen (un grupo
    por subcarpeta ingerida) — no hay ninguna lista fija de temas ni de
    categorías del demo. Si un dev ingesta sus propios PDFs de otro
    dominio, este endpoint refleja esas carpetas y archivos tal cual.
    """
    from retrieval.vector_store import list_topics_grouped

    try:
        categories = list_topics_grouped()
    except Exception as exc:
        logger.exception("/library/topics — error listando sources de ChromaDB")
        return JSONResponse(
            content={"ok": False, "data": {"categories": []}, "error": str(exc)},
            status_code=200,
        )

    return JSONResponse(
        content={"ok": True, "data": {"categories": categories}, "error": None},
        status_code=200,
    )


# ── /portfolio/upload ─────────────────────────────────────────────────────


@app.post("/portfolio/upload")
async def portfolio_upload(
    file: UploadFile,
    user_id: str = Form(default="demo"),
) -> JSONResponse:
    """Acepta un export de cartera de Bullmarket en Excel (.xlsx) o CSV.

    Valida la presencia de columnas, parsea las filas con precisión Decimal,
    las inserta en la tabla ``operaciones`` y devuelve un resumen con la cantidad
    de filas, instrumentos omitidos y advertencias.

    Devuelve ``400`` para formatos no soportados o errores de schema; ``422``
    cuando FastAPI rechaza el archivo por validación propia.
    """
    from portfolio.parser import (
        FileTooLargeError,
        UnsupportedFormatError,
        insert_operaciones,
        parse_file,
    )
    from portfolio.validator import MissingColumnsError

    # ── valida la extensión temprano ────────────────────────────────────
    if not file.filename:
        return JSONResponse(
            status_code=400, content={"ok": False, "error": "No se recibió ningún archivo"}
        )

    suffix = Path(file.filename).suffix.lower()
    if suffix not in (".xlsx", ".csv"):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "Solo acepto archivos Excel o CSV."},
        )

    # ── guarda en archivo temporal para que los parsers puedan hacer seek ─
    content = await file.read()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        rows = parse_file(tmp_path, broker_id=1, moneda="ARS")
    except UnsupportedFormatError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    except FileTooLargeError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    except MissingColumnsError as exc:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "error": str(exc),
                "missing_columns": exc.missing,
                "found_columns": exc.found,
            },
        )
    except Exception as exc:
        logger.exception("portfolio/upload — parse error")
        return JSONResponse(
            status_code=400, content={"ok": False, "error": f"Error al parsear el archivo: {exc}"}
        )
    finally:
        tmp_path.unlink(missing_ok=True)

    # ── inserta en la base de datos ─────────────────────────────────────
    if not rows:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "El archivo no contiene filas de datos válidas."},
        )

    try:
        with get_connection() as conn:
            inserted = insert_operaciones(conn, rows, user_id=user_id)
            conn.commit()
    except Exception as exc:
        logger.exception("portfolio/upload — DB insert error")
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": f"Error al guardar en la base de datos: {exc}"},
        )

    # ── resumen ─────────────────────────────────────────────────────────
    distinct_tickers = {r.ticker for r in rows if r.ticker}
    omitted = sum(1 for r in rows if r.ticker is None)

    return JSONResponse(
        content={
            "ok": True,
            "data": {
                "inserted": inserted,
                "distinct_tickers": len(distinct_tickers),
                "omitted": omitted,
                "message": (
                    f"{inserted} operaciones procesadas, {len(distinct_tickers)} especies distintas."
                    + (f" {omitted} filas sin especie (recibos, pagos, etc.)." if omitted else "")
                ),
            },
            "error": None,
        },
        status_code=200,
    )


# ── endpoint /chat del agente (Fase 5 + 7) ─────────────────────────────────


@app.post("/chat")
async def chat_endpoint(payload: ChatRequest) -> JSONResponse:
    """Enruta un mensaje de usuario a través del agente cíclico de LangGraph.

    Devuelve la respuesta final de la IA con metadata de intención y evidencia.
    Las conversaciones están aisladas por ``thread_id``.

    La Fase 7 agrega enriquecimiento de trazas de LangSmith, audit logging y
    registro de métricas para cada invocación.
    """
    from agente import fresh_state, save_checkpoint
    from observabilidad import (
        enrich_trace_metadata,
        log_audit_event,
        record_request,
        traced_graph_invoke,
    )

    message = payload.message
    thread_id = payload.thread_id
    error_str: str | None = None
    intent: str | None = None
    evidence_passed: bool | None = None
    answer = ""
    trace_info: dict[str, Any] = {}

    try:
        graph = _get_agent()
        state = fresh_state(message)
        state["messages"] = [HumanMessage(content=message)]

        # Fase 7: usa el wrapper con trazas (registra timing)
        result, trace_info = traced_graph_invoke(graph, state, thread_id=thread_id)

        # Extrae el último mensaje de la IA
        ai_messages = [
            m for m in result.get("messages", [])
            if hasattr(m, "type") and m.type == "ai"
        ]
        answer = ai_messages[-1].content if ai_messages else "No pude generar una respuesta."
        intent = result.get("intent") or trace_info.get("intent")
        evidence_passed = result.get("evidence_passed", False)

        # Persiste un checkpoint liviano
        save_checkpoint(thread_id, result)

    except Exception as exc:
        logger.exception("/chat — unhandled error")
        error_str = str(exc)
        answer = f"❌ Error interno: {error_str}"

    # ── Fase 7: extrae datos de auditoría del resultado ──────────────────
    tool_results = result.get("tool_results", []) if result else []
    tools_called_names: list[str] = [
        tr.get("meta", {}).get("tool", "unknown")
        for tr in tool_results
        if isinstance(tr, dict) and tr.get("meta", {}).get("tool")
    ] or [intent or "unknown"]

    # Determina el estado de evidencia para auditoría
    ev_status = "not_applicable"
    if intent in ("educativa", "comparacion"):
        ev_status = "passed" if evidence_passed else "failed"

    # Cuenta errores de tools para métricas
    tool_errors = sum(1 for tr in tool_results if isinstance(tr, dict) and not tr.get("ok"))

    # Fase 7: captura uso de tokens y costo
    token_usage = result.get("token_usage", 0) if result else 0
    cost_per_run = token_usage * settings.LLM_COST_PER_1M_TOKENS / 1_000_000

    # ── Fase 7: enriquece la traza de LangSmith ──────────────────────────
    enrich_trace_metadata(
        thread_id=thread_id,
        intent=intent,
        tools_called=tools_called_names,
        response_time_ms=trace_info.get("response_time_ms", 0),
        token_estimate=token_usage or trace_info.get("token_estimate", 0),
        run_id=result.get("run_id", "") if result else "",
        error=error_str,
    )

    # ── Fase 7: escribe audit log ────────────────────────────────────────
    log_audit_event(
        thread_id=thread_id,
        intent=intent,
        nodes_visited=["router", "retrieve", "tool_executor", "generate", "evidence_gate", "respond"],
        tools_called=tools_called_names,
        input_summary=message,
        output_summary=answer,
        evidence_status=ev_status,
        error_if_any=error_str,
        run_id=result.get("run_id", "") if result else "",
    )

    # ── Fase 7: registra métricas ───────────────────────────────────────
    record_request(
        intent=intent,
        response_time_ms=trace_info.get("response_time_ms", 0),
        evidence_passed=evidence_passed if intent in ("educativa", "comparacion") else None,
        tool_errors=tool_errors,
        token_usage=token_usage,
        cost_per_run=cost_per_run,
    )

    return JSONResponse(
        content={
            "ok": True,
            "data": {
                "answer": answer,
                "intent": intent,
                "evidence_passed": evidence_passed if evidence_passed is not None else False,
                "retry_count": result.get("retry_count", 0) if result else 0,
                "thread_id": thread_id,
            },
            "error": None,
        },
        status_code=200,
    )
