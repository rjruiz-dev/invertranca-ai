"""LangGraph agent state schema.

Defines the ``AgentState`` TypedDict used by every node in the graph.
Follows design §5 (LangGraph Agent Design).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """Shared state propagated through every LangGraph node.

    Nodes read from and write to these keys; the graph runtime
    merges updates additively (via ``add_messages`` for chat history).
    """

    # ── conversation ────────────────────────────────────────────────────
    messages: Annotated[list[BaseMessage], add_messages]

    # ── routing ─────────────────────────────────────────────────────────
    intent: str | None                # educativa | cartera | activo | contexto | hipotesis | alerta | comparacion
    intent_confidence: float

    # ── extracted entities ──────────────────────────────────────────────
    extracted_entities: dict[str, Any]  # {ticker, timeframe, target, condition, ...}

    # ── missing-data tracking ───────────────────────────────────────────
    missing_fields: list[str]

    # ── portfolio ───────────────────────────────────────────────────────
    portfolio_id: int | None

    # ── RAG context ─────────────────────────────────────────────────────
    retrieved_docs: list[Any]

    # ── tool orchestration ──────────────────────────────────────────────
    tool_calls: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]

    # ── answer pipeline ─────────────────────────────────────────────────
    draft_answer: str
    final_answer: str
    evidence_passed: bool

    # ── retry / telemetry ───────────────────────────────────────────────
    retry_count: int                         # 0..2, enforced by evidence gate
    token_usage: int                         # cumulative LLM tokens consumed in this run
    run_id: str


def fresh_state(message: str) -> AgentState:
    """Return a minimal initial state seeded with a user message.

    Args:
        message: The first user utterance to route.

    Returns:
        A ``dict`` conforming to ``AgentState`` with safe defaults.
    """
    return AgentState(
        messages=[],  # caller must add the HumanMessage separately
        intent=None,
        intent_confidence=0.0,
        extracted_entities={},
        missing_fields=[],
        portfolio_id=None,
        retrieved_docs=[],
        tool_calls=[],
        tool_results=[],
        draft_answer="",
        final_answer="",
        evidence_passed=False,
        retry_count=0,
        token_usage=0,
        run_id=str(uuid.uuid4()),
    )
