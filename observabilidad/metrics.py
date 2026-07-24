"""Contadores de métricas en memoria respaldados por una tabla SQLite opcional.

Las métricas se incrementan en proceso por velocidad y pueden volcarse periódicamente
a SQLite (la tabla ``metrics``) o calcularse on-demand desde el audit log. El endpoint
``GET /metrics`` usa este módulo.

Contadores:
  - ``total_requests``: cantidad de invocaciones de ``/chat``.
  - ``avg_response_time_ms``: promedio móvil de la latencia de graph-invoke.
  - ``p95_response_time_ms``: percentil 95 de la latencia de graph-invoke.
  - ``requests_by_intent``: histograma de etiquetas de intención vistas.
  - ``evidence_gate_failures``: veces que el evidence gate rechazó una respuesta.
  - ``tool_call_errors``: veces que una tool devolvió ``ok: false``.
  - ``total_tokens``: tokens acumulados consumidos por el LLM.
  - ``avg_tokens_per_request``: promedio de tokens por request.
  - ``total_cost``: costo estimado del LLM.
  - ``avg_cost_per_request``: costo promedio por request.
  - ``hallucination_rate``: fallos del evidence gate por request.

Todos los contadores son thread-safe mediante un lock reentrante.
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from typing import Any

from config.settings import settings

logger = logging.getLogger(__name__)

# ── contadores en memoria (thread-safe) ────────────────────────────────────

_lock = threading.Lock()

_total_requests: int = 0
_total_response_time_ms: float = 0.0
_response_times: list[float] = []
_evidence_gate_failures: int = 0
_tool_call_errors: int = 0
_requests_by_intent: defaultdict[str, int] = defaultdict(int)
_total_tokens: int = 0
_total_cost: float = 0.0

_MAX_RESPONSE_TIMES = 1000


# ── API pública ───────────────────────────────────────────────────────────


def _calculate_cost(token_usage: int, cost_per_1m: float) -> float:
    """Devuelve el costo estimado dado los tokens consumidos y el precio por 1M de tokens."""
    return token_usage * cost_per_1m / 1_000_000


def record_request(
    intent: str | None = None,
    response_time_ms: float = 0.0,
    evidence_passed: bool | None = None,
    tool_errors: int = 0,
    token_usage: int = 0,
    cost_per_run: float | None = None,
) -> None:
    """Incrementa los contadores relevantes tras un solo request de chat.

    Args:
        intent: Etiqueta de intención detectada (o ``None``).
        response_time_ms: Latencia de reloj de pared en milisegundos.
        evidence_passed: ``True`` cuando el evidence gate pasó, ``False`` en
            fallo, ``None`` cuando no aplica.
        tool_errors: Cantidad de tool calls que devolvieron ``ok: false``.
        token_usage: Tokens totales del LLM consumidos durante la corrida.
        cost_per_run: Costo explícito de esta corrida. Si es ``None``, se
            estima a partir de ``token_usage`` y ``settings.LLM_COST_PER_1M_TOKENS``.
    """
    global _total_requests, _total_response_time_ms, _evidence_gate_failures
    global _tool_call_errors, _total_tokens, _total_cost

    with _lock:
        _total_requests += 1
        _total_response_time_ms += response_time_ms
        _response_times.append(response_time_ms)
        if len(_response_times) > _MAX_RESPONSE_TIMES:
            _response_times.pop(0)
        if intent:
            _requests_by_intent[intent] += 1
        if evidence_passed is False:
            _evidence_gate_failures += 1
        if tool_errors:
            _tool_call_errors += tool_errors
        _total_tokens += token_usage
        if cost_per_run is None:
            cost_per_run = _calculate_cost(token_usage, settings.LLM_COST_PER_1M_TOKENS)
        _total_cost += cost_per_run


def snapshot() -> dict[str, Any]:
    """Devuelve una snapshot de todas las métricas en un punto dado.

    Devuelve un dict adecuado para la respuesta JSON de ``GET /metrics``.
    La respuesta incluye:

    - ``total_requests``
    - ``avg_response_time_ms``
    - ``p95_response_time_ms``
    - ``requests_by_intent``
    - ``evidence_gate_failures``
    - ``tool_call_errors``
    - ``hallucination_rate``
    - ``total_tokens``
    - ``avg_tokens_per_request``
    - ``total_cost``
    - ``avg_cost_per_request``
    """
    with _lock:
        avg = (_total_response_time_ms / _total_requests) if _total_requests > 0 else 0.0
        hallucination_rate = (
            _evidence_gate_failures / _total_requests if _total_requests > 0 else 0.0
        )
        p95 = 0.0
        if _response_times:
            sorted_times = sorted(_response_times)
            idx = int(len(sorted_times) * 0.95)
            if idx >= len(sorted_times):
                idx = len(sorted_times) - 1
            p95 = sorted_times[idx]
        avg_tokens = (_total_tokens / _total_requests) if _total_requests > 0 else 0.0
        avg_cost = (_total_cost / _total_requests) if _total_requests > 0 else 0.0

        return {
            "total_requests": _total_requests,
            "avg_response_time_ms": round(avg, 2),
            "p95_response_time_ms": round(p95, 2),
            "requests_by_intent": dict(_requests_by_intent),
            "evidence_gate_failures": _evidence_gate_failures,
            "tool_call_errors": _tool_call_errors,
            "hallucination_rate": round(hallucination_rate, 4),
            "total_tokens": _total_tokens,
            "avg_tokens_per_request": round(avg_tokens, 2),
            "total_cost": round(_total_cost, 6),
            "avg_cost_per_request": round(avg_cost, 6),
        }


def reset() -> None:
    """Resetea todos los contadores a cero. Principalmente útil para testing."""
    global _total_requests, _total_response_time_ms, _evidence_gate_failures
    global _tool_call_errors, _requests_by_intent, _response_times
    global _total_tokens, _total_cost

    with _lock:
        _total_requests = 0
        _total_response_time_ms = 0.0
        _response_times = []
        _evidence_gate_failures = 0
        _tool_call_errors = 0
        _requests_by_intent = defaultdict(int)
        _total_tokens = 0
        _total_cost = 0.0
