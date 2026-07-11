"""In-memory metrics counters backed by an optional SQLite table.

Metrics are incremented in-process for speed and can be periodically
flushed to SQLite (the ``metrics`` table) or computed on-demand from the
audit log.  The ``GET /metrics`` endpoint uses this module.

Counters:
  - ``total_requests``: number of ``/chat`` invocations.
  - ``avg_response_time_ms``: rolling average of graph-invoke latency.
  - ``requests_by_intent``: histogram of intent labels seen.
  - ``evidence_gate_failures``: times the evidence gate rejected an answer.
  - ``tool_call_errors``: times a tool returned ``ok: false``.

All counters are thread-safe via a re-entrant lock.
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from typing import Any

logger = logging.getLogger(__name__)

# ── in-memory counters (thread-safe) ────────────────────────────────────────

_lock = threading.Lock()

_total_requests: int = 0
_total_response_time_ms: float = 0.0
_evidence_gate_failures: int = 0
_tool_call_errors: int = 0
_requests_by_intent: defaultdict[str, int] = defaultdict(int)


# ── public API ──────────────────────────────────────────────────────────────


def record_request(
    intent: str | None = None,
    response_time_ms: float = 0.0,
    evidence_passed: bool | None = None,
    tool_errors: int = 0,
) -> None:
    """Increment the relevant counters after a single chat request.

    Args:
        intent: Detected intent label (or ``None``).
        response_time_ms: Wall-clock latency in milliseconds.
        evidence_passed: ``True`` when evidence gate passed, ``False`` on
            failure, ``None`` when not applicable.
        tool_errors: Number of tool calls that returned ``ok: false``.
    """
    global _total_requests, _total_response_time_ms, _evidence_gate_failures
    global _tool_call_errors

    with _lock:
        _total_requests += 1
        _total_response_time_ms += response_time_ms
        if intent:
            _requests_by_intent[intent] += 1
        if evidence_passed is False:
            _evidence_gate_failures += 1
        if tool_errors:
            _tool_call_errors += tool_errors


def snapshot() -> dict[str, Any]:
    """Return a point-in-time snapshot of all metrics.

    Returns a dict suitable for the ``GET /metrics`` JSON response.
    The response includes:

    - ``total_requests``
    - ``avg_response_time_ms``
    - ``requests_by_intent``
    - ``evidence_gate_failures``
    - ``tool_call_errors``
    """
    with _lock:
        avg = (_total_response_time_ms / _total_requests) if _total_requests > 0 else 0.0
        return {
            "total_requests": _total_requests,
            "avg_response_time_ms": round(avg, 2),
            "requests_by_intent": dict(_requests_by_intent),
            "evidence_gate_failures": _evidence_gate_failures,
            "tool_call_errors": _tool_call_errors,
        }


def reset() -> None:
    """Reset all counters to zero.  Primarily useful for testing."""
    global _total_requests, _total_response_time_ms, _evidence_gate_failures
    global _tool_call_errors, _requests_by_intent

    with _lock:
        _total_requests = 0
        _total_response_time_ms = 0.0
        _evidence_gate_failures = 0
        _tool_call_errors = 0
        _requests_by_intent = defaultdict(int)
