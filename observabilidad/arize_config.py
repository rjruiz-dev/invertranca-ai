"""Arize Phoenix tracing configuration for InverTranca AI.

Phoenix runs as its OWN service (see the ``phoenix`` container in
docker-compose); this module only wires the application to it. When enabled
from the FastAPI lifespan it:

1. Points the OTLP exporter at ``settings.PHOENIX_COLLECTOR_ENDPOINT``.
2. Auto-instruments LangChain / LangGraph via ``LangChainInstrumentor``.
3. Exposes a manual ``trace_span`` context manager for the agent nodes
   (router, retrieve, generate, evidence_gate, …).

Why a separate service, not ``px.launch_app()`` in this process: launching
Phoenix in-process downloads a WASM runtime and initialises a sandbox on
first start, which exceeds ``launch_app``'s own non-configurable startup
timeout — it fails with "server took too long to start" and leaves the
exporter shipping spans to a port nobody listens on. A dedicated container
starts on its own schedule and is the way Phoenix is run outside notebooks.

All failures are non-fatal: if the packages are missing or registration
fails, tracing is disabled and the application continues normally. In that
case :func:`is_arize_enabled` reports ``False`` — it reflects the outcome,
never the configuration flag.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)

_tracing_enabled: bool = False


# ═══════════════════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════════════════


def setup_arize() -> bool:
    """Start the in-process Arize Phoenix collector when ``PHOENIX_ENABLED`` is true.

    Instruments LangChain / LangGraph automatically so every chain invocation,
    tool call, and LLM request appears in the Phoenix UI. If the port is already
    in use or any dependency is missing, the function logs a warning and returns
    ``False`` without raising.

    Returns:
        ``True`` when Phoenix was launched and LangChain instrumented,
        ``False`` otherwise.
    """
    if not settings.PHOENIX_ENABLED:
        logger.debug("Arize Phoenix disabled — PHOENIX_ENABLED=false")
        return False

    global _tracing_enabled

    try:
        from openinference.instrumentation.langchain import LangChainInstrumentor
        from phoenix.otel import register

        # Point the exporter at the collector service before registering.
        os.environ["PHOENIX_COLLECTOR_ENDPOINT"] = settings.PHOENIX_COLLECTOR_ENDPOINT

        tracer_provider = register()
        LangChainInstrumentor().instrument(tracer_provider=tracer_provider)

        _tracing_enabled = True
        logger.info(
            "Arize Phoenix tracing registered — exporting to %s",
            settings.PHOENIX_COLLECTOR_ENDPOINT,
        )
        return True
    except Exception as exc:
        _tracing_enabled = False
        logger.warning("Arize Phoenix setup failed (non-fatal): %s", exc)
        return False


def is_arize_enabled() -> bool:
    """Return ``True`` when instrumentation is registered AND still enabled.

    Both conditions matter, and the original used the wrong operator:
    ``bool(_phoenix_session) or settings.PHOENIX_ENABLED`` reported Arize as
    active whenever the flag was on, even when registration had failed — so
    ``GET /health`` said "configured" in the same run whose logs said tracing
    was disabled. Reporting only the outcome is wrong too: it would ignore
    the flag as a kill switch. Require both.
    """
    return _tracing_enabled and settings.PHOENIX_ENABLED


@contextmanager
def trace_span(name: str, metadata: dict[str, Any] | None = None):
    """Manual OpenTelemetry span context manager for non-LangChain code.

    Useful for wrapping the agent nodes (router, retrieve, generate,
    evidence_gate) so each step appears as a distinct span in Phoenix.
    When Phoenix is disabled this becomes a transparent no-op.

    Args:
        name: Span name, e.g. ``"router_node"``.
        metadata: Optional key/value attributes to attach to the span.

    Yields:
        The active span (or ``None`` when tracing is disabled).
    """
    if not is_arize_enabled():
        yield None
        return

    try:
        from opentelemetry import trace

        tracer = trace.get_tracer(__name__)
        with tracer.start_as_current_span(name) as span:
            if metadata:
                for key, value in metadata.items():
                    try:
                        span.set_attribute(key, value)
                    except Exception:
                        pass
            yield span
    except Exception:
        yield None


# Keep the original function name used in the proposal for discoverability.
launch_phoenix_ui = setup_arize
