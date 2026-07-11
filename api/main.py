"""FastAPI application entry point for InverTranca AI.

Phase 1 delivers the /health endpoint and database bootstrap.
Phase 4 adds the portfolio upload endpoint.
Phase 5 adds the /chat agent endpoint.
Phase 7 adds LangSmith tracing, audit logging, /metrics, and
enriched /health checks (SQLite + ChromaDB reachability).
"""

import logging
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, UploadFile
from fastapi.responses import JSONResponse
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from api.db import get_connection, init_db
from config.logging_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)


# ── request models ───────────────────────────────────────────────────────


class ChatRequest(BaseModel):
    """Payload for ``POST /chat``."""

    message: str = Field(..., min_length=1, description="User message text")
    thread_id: str = Field(default="default", description="Conversation thread identifier")


# ── module-level graph (lazy) ─────────────────────────────────────────────

_agent_graph: Any = None


def _get_agent():
    """Return (or build) the compiled LangGraph agent singleton."""
    global _agent_graph
    if _agent_graph is None:
        from agente import build_graph

        _agent_graph = build_graph()
    return _agent_graph


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Startup / shutdown lifecycle.

    On startup: initialise SQLite database and configure LangSmith tracing.
    """
    logger.info("Starting InverTranca AI …")
    init_db()

    # Phase 7: set up LangSmith tracing (no-op when key is absent)
    try:
        from observabilidad import setup_langsmith

        ls_enabled = setup_langsmith()
        logger.info("LangSmith tracing: %s", "enabled" if ls_enabled else "disabled")
    except Exception as exc:
        logger.warning("LangSmith setup skipped: %s", exc)

    yield
    logger.info("Shutting down InverTranca AI …")


app = FastAPI(
    title="InverTranca AI",
    version="0.1.0",
    lifespan=lifespan,
)


# ── /health (Phase 1 + 7) ──────────────────────────────────────────────────


@app.get("/health")
def health() -> JSONResponse:
    """Probe endpoint for Docker Compose and K8s health checks.

    Phase 7 extends the simple ok response with SQLite and ChromaDB
    reachability checks.  Any failing component degrades the status
    to ``"degraded"`` and lists the failing checks.
    """
    checks: dict[str, str] = {}
    all_ok = True

    # ── SQLite reachability ─────────────────────────────────────────────
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1")
        checks["sqlite"] = "ok"
    except Exception as exc:
        checks["sqlite"] = f"error: {exc}"
        all_ok = False

    # ── ChromaDB reachability ───────────────────────────────────────────
    try:
        import chromadb
        from config.settings import settings

        client = chromadb.HttpClient(
            host=settings.CHROMA_HOST,
            port=settings.CHROMA_PORT,
        )
        client.heartbeat()
        checks["chromadb"] = "ok"
    except Exception as exc:
        checks["chromadb"] = f"error: {exc}"
        all_ok = False

    # ── LangSmith connectivity (best-effort) ────────────────────────────
    try:
        from observabilidad import is_langsmith_enabled

        if is_langsmith_enabled():
            checks["langsmith"] = "configured"
        else:
            checks["langsmith"] = "disabled"
    except Exception:
        checks["langsmith"] = "unknown"

    status = "ok" if all_ok else "degraded"
    return JSONResponse(content={"status": status, "checks": checks})


# ── /metrics (Phase 7) ──────────────────────────────────────────────────────


@app.get("/metrics")
def metrics_endpoint() -> JSONResponse:
    """Return a snapshot of in-memory observability metrics.

    Counters include total requests, average response time, intent
    distribution, evidence gate failures, and tool call errors.
    """
    from observabilidad import metrics_snapshot

    return JSONResponse(content={"status": "ok", "data": metrics_snapshot()})


# ── /portfolio/upload ───────────────────────────────────────────────────────


@app.post("/portfolio/upload")
async def portfolio_upload(file: UploadFile) -> JSONResponse:
    """Accept a Bullmarket Excel (.xlsx) or CSV portfolio export.

    Validates column presence, parses rows with Decimal precision,
    inserts them into the ``operaciones`` table, and returns a summary
    with row count, omitted instrument count, and any warnings.

    Returns ``400`` for unsupported formats or schema errors; ``422``
    when FastAPI rejects the file from validation itself.
    """
    from portfolio.parser import (
        FileTooLargeError,
        UnsupportedFormatError,
        insert_operaciones,
        parse_file,
    )
    from portfolio.validator import MissingColumnsError

    # ── validate extension early ────────────────────────────────────────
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

    # ── save to temp file so parsers can seek it ────────────────────────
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

    # ── insert into database ────────────────────────────────────────────
    if not rows:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "El archivo no contiene filas de datos válidas."},
        )

    try:
        with get_connection() as conn:
            inserted = insert_operaciones(conn, rows)
            conn.commit()
    except Exception as exc:
        logger.exception("portfolio/upload — DB insert error")
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": f"Error al guardar en la base de datos: {exc}"},
        )

    # ── summary ─────────────────────────────────────────────────────────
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


# ── /chat agent endpoint (Phase 5 + 7) ─────────────────────────────────────


@app.post("/chat")
async def chat_endpoint(payload: ChatRequest) -> JSONResponse:
    """Route a user message through the LangGraph cyclic agent.

    Returns the final AI response with intent and evidence metadata.
    Conversations are isolated by ``thread_id``.

    Phase 7 adds LangSmith trace enrichment, audit logging, and metrics
    recording for every invocation.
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

        # Phase 7: use the traced wrapper (records timing)
        result, trace_info = traced_graph_invoke(graph, state, thread_id=thread_id)

        # Extract the last AI message
        ai_messages = [
            m for m in result.get("messages", [])
            if hasattr(m, "type") and m.type == "ai"
        ]
        answer = ai_messages[-1].content if ai_messages else "No pude generar una respuesta."
        intent = result.get("intent") or trace_info.get("intent")
        evidence_passed = result.get("evidence_passed", False)

        # Persist lightweight checkpoint
        save_checkpoint(thread_id, result)

    except Exception as exc:
        logger.exception("/chat — unhandled error")
        error_str = str(exc)
        answer = f"❌ Error interno: {error_str}"

    # ── Phase 7: extract audit data from result ──────────────────────────
    tool_results = result.get("tool_results", []) if result else []
    tools_called_names: list[str] = [
        tr.get("meta", {}).get("tool", "unknown")
        for tr in tool_results
        if isinstance(tr, dict) and tr.get("meta", {}).get("tool")
    ] or [intent or "unknown"]

    # Determine evidence status for audit
    ev_status = "not_applicable"
    if intent in ("educativa", "comparacion"):
        ev_status = "passed" if evidence_passed else "failed"

    # Count tool errors for metrics
    tool_errors = sum(1 for tr in tool_results if isinstance(tr, dict) and not tr.get("ok"))

    # ── Phase 7: enrich LangSmith trace ──────────────────────────────────
    enrich_trace_metadata(
        thread_id=thread_id,
        intent=intent,
        tools_called=tools_called_names,
        response_time_ms=trace_info.get("response_time_ms", 0),
        token_estimate=trace_info.get("token_estimate", 0),
        run_id=result.get("run_id", "") if result else "",
        error=error_str,
    )

    # ── Phase 7: write audit log ─────────────────────────────────────────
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

    # ── Phase 7: record metrics ──────────────────────────────────────────
    record_request(
        intent=intent,
        response_time_ms=trace_info.get("response_time_ms", 0),
        evidence_passed=evidence_passed if intent in ("educativa", "comparacion") else None,
        tool_errors=tool_errors,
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
