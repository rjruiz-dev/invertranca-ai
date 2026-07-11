"""LangGraph state-machine builder for the InverTranca AI cyclic agent.

Assembles nodes into a ``StateGraph`` with routing edges, retry logic,
and an evidence gate.  Follows design §5 (LangGraph Agent Design).
"""

from __future__ import annotations

import logging

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from agente.nodes import (
    ask_missing_node,
    evidence_gate_node,
    generate_node,
    respond_node,
    retrieve_node,
    router_node,
    tool_executor_node,
)
from agente.state import AgentState

logger = logging.getLogger(__name__)


def _route_after_router(state: AgentState) -> str:
    """Conditional edge after the router node.

    Returns the next node name depending on intent and whether required
    fields are missing.
    """
    missing = state.get("missing_fields", [])
    intent = state.get("intent", "")

    if missing:
        return "ask_missing"

    if intent in ("educativa", "comparacion"):
        return "retrieve"
    if intent in ("activo", "cartera", "alerta", "hipotesis"):
        return "tool_executor"
    # contexto and unknowns go straight to generate
    return "generate"


def _route_after_evidence(state: AgentState) -> str:
    """Conditional edge after the evidence gate.

    Retries generation up to ``MAX_RETRY_COUNT``; falls back to respond
    when retries are exhausted or evidence passes.
    """
    evidence_passed = state.get("evidence_passed", False)
    retry_count = state.get("retry_count", 0)

    if evidence_passed:
        return "respond"

    if retry_count < 2:
        return "generate"

    return "respond"


def build_graph(checkpointer: MemorySaver | None = None) -> StateGraph:
    """Construct and compile the InverTranca AI agent graph.

    Args:
        checkpointer: Optional ``MemorySaver`` or SQLite-backed saver for
            conversation persistence.  When ``None`` a fresh ``MemorySaver``
            is used (stateless across restarts).

    Returns:
        A compiled ``StateGraph`` ready to ``.invoke()`` or ``.stream()``.
    """
    builder = StateGraph(AgentState)

    # ── register nodes ──────────────────────────────────────────────────
    builder.add_node("router", router_node)
    builder.add_node("ask_missing", ask_missing_node)
    builder.add_node("retrieve", retrieve_node)
    builder.add_node("tool_executor", tool_executor_node)
    builder.add_node("generate", generate_node)
    builder.add_node("evidence_gate", evidence_gate_node)
    builder.add_node("respond", respond_node)

    # ── edges ───────────────────────────────────────────────────────────
    builder.set_entry_point("router")

    builder.add_conditional_edges("router", _route_after_router, {
        "ask_missing": "ask_missing",
        "retrieve": "retrieve",
        "tool_executor": "tool_executor",
        "generate": "generate",
    })

    # ask_missing → END (waits for next user message)
    builder.add_edge("ask_missing", END)

    # retrieve / tool_executor → generate
    builder.add_edge("retrieve", "generate")
    builder.add_edge("tool_executor", "generate")

    # generate → evidence_gate
    builder.add_edge("generate", "evidence_gate")

    # evidence_gate → respond | generate (retry loop)
    builder.add_conditional_edges("evidence_gate", _route_after_evidence, {
        "respond": "respond",
        "generate": "generate",
    })

    builder.add_edge("respond", END)

    # ── compile ─────────────────────────────────────────────────────────
    if checkpointer is None:
        checkpointer = MemorySaver()

    compiled = builder.compile(checkpointer=checkpointer)
    logger.info("Graph built with %d nodes", len(builder.nodes))
    return compiled
