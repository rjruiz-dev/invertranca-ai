"""FastAPI application entry point for InverTranca AI.

Phase 1 delivers the /health endpoint and database bootstrap.
Later phases will add /chat, /portfolio, /ticker, and /alerts.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from api.db import init_db
from config.logging_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)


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
