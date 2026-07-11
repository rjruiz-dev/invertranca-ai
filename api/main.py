"""FastAPI application entry point for InverTranca AI.

Phase 1 delivers the /health endpoint and database bootstrap.
Phase 4 adds the portfolio upload endpoint.
Phase 5 adds the /chat agent endpoint.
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

    On startup: initialize the SQLite database.
    """
    logger.info("Starting InverTranca AI …")
    init_db()
    yield
    logger.info("Shutting down InverTranca AI …")


app = FastAPI(
    title="InverTranca AI",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health() -> JSONResponse:
    """Probe endpoint for Docker Compose and K8s health checks.

    Phase 1 returns a simple ok.
    Later phases will also verify SQLite and ChromaDB reachability.
    """
    return JSONResponse(content={"status": "ok"})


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


# ── /chat agent endpoint (Phase 5) ───────────────────────────────────────


@app.post("/chat")
async def chat_endpoint(payload: ChatRequest) -> JSONResponse:
    """Route a user message through the LangGraph cyclic agent.

    Returns the final AI response with intent and evidence metadata.
    Conversations are isolated by ``thread_id``.
    """
    from agente import fresh_state, save_checkpoint

    try:
        graph = _get_agent()
        state = fresh_state(payload.message)
        state["messages"] = [HumanMessage(content=payload.message)]

        result = graph.invoke(
            state,
            config={"configurable": {"thread_id": payload.thread_id}},
        )

        # Extract the last AI message
        ai_messages = [
            m for m in result.get("messages", [])
            if hasattr(m, "type") and m.type == "ai"
        ]
        answer = ai_messages[-1].content if ai_messages else "No pude generar una respuesta."

        # Persist lightweight checkpoint
        save_checkpoint(payload.thread_id, result)

        return JSONResponse(
            content={
                "ok": True,
                "data": {
                    "answer": answer,
                    "intent": result.get("intent"),
                    "evidence_passed": result.get("evidence_passed", False),
                    "retry_count": result.get("retry_count", 0),
                    "thread_id": payload.thread_id,
                },
                "error": None,
            },
            status_code=200,
        )

    except Exception as exc:
        logger.exception("/chat — unhandled error")
        return JSONResponse(
            content={"ok": False, "data": None, "error": str(exc)},
            status_code=500,
        )
