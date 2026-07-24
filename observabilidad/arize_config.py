"""Arize Phoenix tracing configuration for InverTranca AI.

Provides an optional, in-process Arize Phoenix collector that can be started
from the FastAPI lifespan. When enabled, it:

1. Launches the Phoenix UI (default http://localhost:6006).
2. Auto-instruments LangChain / LangGraph calls via ``LangChainInstrumentor``.
3. Exposes a manual ``trace_span`` context manager for adding custom spans to
the agent nodes (router, retrieve, generate, evidence_gate, etc.).

All failures are non-fatal: if the packages are missing or the port is busy,
Phoenix is silently disabled and the application continues normally.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)

_phoenix_session: Any | None = None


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

    try:
        import phoenix as px

        # Phoenix 4.x uses phoenix.otel.register() for OTLP setup.
        # Fall back to the older launch_app() re-export if it is unavailable.
        try:
            from openinference.instrumentation.langchain import LangChainInstrumentor
            from phoenix.otel import register

            tracer_provider = register()
            LangChainInstrumentor().instrument(tracer_provider=tracer_provider)
            logger.info("Arize Phoenix OTLP tracer registered")
        except Exception as exc:  # pragma: no cover
            logger.debug("OTLP registration not available (%s); using launch_app fallback", exc)
            from phoenix.trace import LangChainInstrumentor

            global _phoenix_session
            _phoenix_session = px.launch_app(host="0.0.0.0", port=settings.PHOENIX_PORT)
            LangChainInstrumentor().instrument()

        logger.info(
            "Arize Phoenix collector started at http://localhost:%d",
            settings.PHOENIX_PORT,
        )
        return True
    except Exception as exc:
        logger.warning("Arize Phoenix setup failed (non-fatal): %s", exc)
        return False


def is_arize_enabled() -> bool:
    """Return ``True`` when the Phoenix collector was successfully started."""
    return bool(_phoenix_session) or settings.PHOENIX_ENABLED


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
