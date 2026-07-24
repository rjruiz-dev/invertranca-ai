"""LangSmith tracing configuration for InverTranca AI.

Sets up LangSmith automatic tracing when a LANGSMITH_API_KEY is provided.
Provides a convenience wrapper that enriches graph-invoke traces with
custom metadata (thread_id, intent, tools_called, response_time, token_estimate).

When ``LANGSMITH_API_KEY`` is absent, tracing is silently disabled — no
errors are raised and all wrapper calls become transparent pass-throughs.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)

# ── public API ──────────────────────────────────────────────────────────────


def setup_langsmith() -> bool:
    """Configure LangSmith environment variables from application settings.

    Must be called early (before any LangChain/LangGraph import) so the
    automatic tracing integration picks up the correct project and endpoint.

    Returns:
        ``True`` when the API key is set (tracing active), ``False`` otherwise.
    """
    if not settings.LANGSMITH_API_KEY:
        logger.debug("LangSmith tracing disabled — LANGSMITH_API_KEY is empty")
        return False

    os.environ["LANGCHAIN_TRACING_V2"] = str(settings.LANGCHAIN_TRACING_V2).lower()
    os.environ["LANGSMITH_API_KEY"] = settings.LANGSMITH_API_KEY
    os.environ["LANGSMITH_PROJECT"] = settings.LANGSMITH_PROJECT
    os.environ["LANGSMITH_ENDPOINT"] = settings.LANGSMITH_ENDPOINT

    logger.info(
        "LangSmith tracing enabled → project=%r endpoint=%s",
        settings.LANGSMITH_PROJECT,
        settings.LANGSMITH_ENDPOINT,
    )
    return True


def is_langsmith_enabled() -> bool:
    """Return ``True`` when LangSmith tracing is configured and active."""
    return bool(settings.LANGSMITH_API_KEY)


def enrich_trace_metadata(
    thread_id: str,
    intent: str | None = None,
    tools_called: list[str] | None = None,
    response_time_ms: float | None = None,
    token_estimate: int | None = None,
    run_id: str | None = None,
    error: str | None = None,
) -> None:
    """Attach custom metadata to the current LangSmith run/trace.

    This function is safe to call even when LangSmith is disabled — it
    becomes a no-op when the API key is absent.

    Args:
        thread_id: Conversation thread identifier.
        intent: Detected intent label (e.g. ``educativa``, ``activo``).
        tools_called: Names of MCP tools invoked during this run.
        response_time_ms: Wall-clock time for the full graph invocation.
        token_estimate: Approximate token count consumed by the LLM call.
        run_id: The agent's internal ``run_id`` for correlation.
        error: Error message if the run failed.
    """
    if not is_langsmith_enabled():
        return

    try:
        from langsmith import Client

        client = Client(
            api_key=settings.LANGSMITH_API_KEY,
            api_url=settings.LANGSMITH_ENDPOINT,
        )

        client.create_run(
            name="graph_invoke",
            run_type="chain",
            inputs={"thread_id": thread_id},
            outputs={"intent": intent, "error": error},
            metadata={
                "thread_id": thread_id,
                "intent": intent or "",
                "tools_called": tools_called or [],
                "response_time_ms": response_time_ms or 0,
                "token_estimate": token_estimate or 0,
                "run_id": run_id or "",
            },
            project_name=settings.LANGSMITH_PROJECT,
            tags=["invertranca-ai"],
        )
        logger.debug("LangSmith trace enriched — thread=%s intent=%s", thread_id, intent)
    except Exception as exc:
        logger.warning("LangSmith trace enrichment failed (non-fatal): %s", exc)


def traced_graph_invoke(
    graph: Any,
    state: dict[str, Any],
    thread_id: str = "default",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Invoke the LangGraph agent with timing and metadata capture.

    Returns a ``(result, trace_info)`` tuple where ``trace_info`` is
    a dict suitable for passing to ``enrich_trace_metadata()``.

    When LangSmith is disabled this function still records timing and
    metadata — only the ``enrich_trace_metadata`` call is skipped by
    the caller.  The ``trace_info`` dict can also be used by the audit log.

    Args:
        graph: A compiled LangGraph ``StateGraph``.
        state: Initial agent state (must include ``run_id``).
        thread_id: Conversation thread identifier.

    Returns:
        ``(result, trace_info)`` where ``trace_info`` contains timing,
        intent, tools_called, tokens, and error fields.
    """
    t0 = time.monotonic()
    error: str | None = None

    try:
        result = graph.invoke(
            state,
            config={"configurable": {"thread_id": thread_id}},
        )
    except Exception as exc:
        elapsed_ms = (time.monotonic() - t0) * 1000
        error = str(exc)[:500]
        return ({}, _build_trace_info(thread_id, state, elapsed_ms, error))

    elapsed_ms = (time.monotonic() - t0) * 1000
    trace_info = _build_trace_info(thread_id, state, elapsed_ms, error)
    # Re-read post-graph values because state may have been updated during the run.
    trace_info["intent"] = result.get("intent") or state.get("intent")
    trace_info["token_estimate"] = result.get("token_usage", state.get("token_usage", 0))
    return (result, trace_info)


# ── helpers ─────────────────────────────────────────────────────────────────


def _build_trace_info(
    thread_id: str,
    state: dict[str, Any],
    response_time_ms: float,
    error: str | None = None,
) -> dict[str, Any]:
    """Extract structured metadata from a graph state snapshot."""
    tools_called: list[str] = []
    for tr in state.get("tool_results", []) or []:
        meta = tr.get("meta", {}) if isinstance(tr, dict) else {}
        tool_name = meta.get("tool") if isinstance(meta, dict) else None
        if tool_name:
            tools_called.append(str(tool_name))

    return {
        "thread_id": thread_id,
        "intent": state.get("intent"),
        "tools_called": tools_called or [state.get("intent", "unknown")],
        "response_time_ms": round(response_time_ms, 2),
        "token_estimate": state.get("token_usage", 0),
        "run_id": state.get("run_id", ""),
        "error": error,
    }
