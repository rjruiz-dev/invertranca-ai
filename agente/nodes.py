"""LangGraph agent nodes — one function per graph state transition.

Each node reads ``AgentState`` and returns a partial state update
that the LangGraph runtime merges back into the shared state.

Intent routing (§5.1), tool orchestration (§5.3), evidence gate (§5.4),
and retry handling (§5.5) all live here.

Phase 6 adds LLM integration via OpenAI-compatible client for scenario
generation and optional low-confidence router fallback.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from openai import OpenAI

from agente.state import AgentState
from config.settings import settings

logger = logging.getLogger(__name__)

# ── LLM client (lazy singleton) ───────────────────────────────────────────

_llm_client: OpenAI | None = None


def _get_llm() -> OpenAI:
    """Return (or create) an OpenAI-compatible client pointing at the
    configured OpenCode Go endpoint."""
    global _llm_client
    if _llm_client is None:
        _llm_client = OpenAI(
            api_key=settings.OPENAI_API_KEY,
            base_url=settings.OPENAI_BASE_URL,
        )
        logger.info("LLM client initialised → %s", settings.OPENAI_BASE_URL)
    return _llm_client


def _call_llm(prompt: str, system: str = "", max_tokens: int | None = None) -> str:
    """Send a prompt to the LLM and return the text response.

    Args:
        prompt: The user/content prompt.
        system: Optional system message.
        max_tokens: Override ``settings.LLM_MAX_TOKENS``.

    Returns:
        The generated text, or a fallback message on error.
    """
    if not settings.OPENAI_API_KEY:
        return prompt  # no-op when no key configured

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    try:
        client = _get_llm()
        response = client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=messages,  # type: ignore[arg-type]
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=max_tokens or settings.LLM_MAX_TOKENS,
        )
        content = response.choices[0].message.content or ""
        logger.info("LLM call → %d tokens used", response.usage.total_tokens if response.usage else 0)
        return content
    except Exception as exc:
        logger.warning("LLM call failed (%s) — falling back to prompt", exc)
        time.sleep(0.5)  # brief backoff
        return prompt

# ── intent keywords mapping (fast path, no LLM call) ──────────────────────

_INTENT_KEYWORDS: dict[str, list[str]] = {
    "educativa": [
        "qué es", "que es", "cómo funciona", "como funciona", "definición",
        "definicion", "explicame", "explicá", "explica", "qué significa",
        "curso", "para qué sirve", "cuándo",
    ],
    "alerta": [
        "alerta", "alertar", "aviso", "avisame", "avisá", "notificar",
        "crear alerta", "nueva alerta", "configurar alerta",
    ],
    "hipotesis": [
        "hipótesis", "hipotesis", "tesis", "thesis",
        "cerrar tesis", "abrir tesis", "registrar tesis",
        "mi predicción", "mi prediccion", "crear hipótesis",
    ],
    "cartera": [
        "cartera", "portfolio", "portafolio", "mis inversiones",
        "analizá mi cartera", "analiza mi cartera", "concentración",
        "concentracion", "asignación", "asignacion", "mis posiciones",
        "riesgo", "subir cartera", "cargar cartera",
    ],
    "activo": [
        "analizá", "analiza", "ticker", "indicadores", "cotización",
        "cotizacion", "precio de", "cuánto está", "cuanto esta",
        "escenario", "diario", "semanal", "mensual",
        "análisis técnico",
    ],
    "comparacion": [
        "compará", "compara", "comparar", "versus", "vs",
        "diferencia entre", "comparación", "comparacion",
        "cuál es mejor", "cual es mejor",
    ],
    "contexto": [
        "contexto", "dado que", "teniendo en cuenta", "con esta información",
        "con esta informacion", "sabiendo que", "mi situación", "mi situacion",
    ],
}


def _rule_router(text: str) -> tuple[str, float]:
    """Keyword-based intent classifier — fast path that saves an LLM call.

    Returns (intent, confidence) where confidence is 1.0 for a single-
    keyword match and 0.0 when nothing matches.
    """
    lower = text.lower()
    scores: dict[str, int] = {}
    for intent, keywords in _INTENT_KEYWORDS.items():
        matched = sum(1 for kw in keywords if kw in lower)
        if matched:
            scores[intent] = matched

    if not scores:
        return "", 0.0

    best = max(scores, key=lambda k: scores[k])  # type: ignore[arg-type]
    return best, 1.0


def _extract_entities(text: str) -> dict[str, Any]:
    """Pull ticker, timeframe, condition, and other structured slots
    from the user message with simple regex heuristics.

    Returns a dict; missing slots are absent (not ``None``).
    """
    entities: dict[str, Any] = {}
    lower = text.lower()

    # ── ticker: 1-5 uppercase letters, optionally prefixed ──────────────
    ticker_match = re.search(r"\b([A-Z]{1,5})\b", text)
    if ticker_match:
        entities["ticker"] = ticker_match.group(1)

    # ── timeframe ───────────────────────────────────────────────────────
    if any(w in lower for w in ("diario", "diaria", "daily", "1d")):
        entities["timeframe"] = "1d"
    elif any(w in lower for w in ("semanal", "semana", "weekly", "1wk")):
        entities["timeframe"] = "1wk"
    elif any(w in lower for w in ("mensual", "mes", "monthly", "1mo")):
        entities["timeframe"] = "1mo"

    # ── condition / target for alerts ───────────────────────────────────
    cond_match = re.search(r"(mayor|superior|por encima|por debajo|menor|inferior)\s+(?:a|de)\s*\$?(\d+[\.,]?\d*)", lower)
    if cond_match:
        direction = cond_match.group(1)
        if direction in ("mayor", "superior", "por encima"):
            entities["condition"] = ">"
        else:
            entities["condition"] = "<"
        entities["target"] = float(cond_match.group(2).replace(",", "."))

    # ── prediction for thesis ───────────────────────────────────────────
    if any(w in lower for w in ("alcista", "bullish", "va a subir")):
        entities["prediction"] = "bullish"
    elif any(w in lower for w in ("bajista", "bearish", "va a bajar")):
        entities["prediction"] = "bearish"
    elif any(w in lower for w in ("neutral", "lateral")):
        entities["prediction"] = "neutral"
    target_match = re.search(r"(?:precio objetivo|target)\s*(?:de)?\s*\$?(\d+[\.,]?\d*)", lower)
    if target_match:
        entities["target_price"] = float(target_match.group(1).replace(",", "."))

    # ── rationale ───────────────────────────────────────────────────────
    rationale_match = re.search(r"(?:porque|por que|razón|razon|motivo)\s*:?\s*(.+)", lower)
    if rationale_match:
        entities["rationale"] = rationale_match.group(1).strip()[:settings.MAX_RATIONALE_TOKENS]

    return entities


# ── nodes ─────────────────────────────────────────────────────────────────


def router_node(state: AgentState) -> dict[str, Any]:
    """Classify the latest human message and route accordingly.

    Uses keyword heuristics first; falls back to ``contexto`` when
    nothing matches.  Sets ``intent``, ``extracted_entities``, and
    ``missing_fields`` in state.
    """
    human_msgs = [m for m in state["messages"] if isinstance(m, HumanMessage)]
    if not human_msgs:
        return {}

    text = human_msgs[-1].content if hasattr(human_msgs[-1], "content") else str(human_msgs[-1])
    if not isinstance(text, str) or not text.strip():
        return {}

    intent, confidence = _rule_router(text)

    # ── LLM fallback for low-confidence keyword classification ─────────
    if (intent == "" or confidence < settings.INTENT_CONFIDENCE_THRESHOLD) and settings.OPENAI_API_KEY:
        try:
            llm_intent = _call_llm(
                prompt=f"Clasificá la intención de este mensaje en UNA sola palabra: "
                f"educativa, activo, cartera, alerta, hipotesis, comparacion, contexto. "
                f"Mensaje: {text}",
                system="Sos un clasificador de intenciones. Respondé solo con la palabra exacta.",
                max_tokens=16,
            )
            llm_intent = llm_intent.strip().lower().rstrip(".")
            valid = {"educativa", "activo", "cartera", "alerta", "hipotesis", "comparacion", "contexto"}
            if llm_intent in valid:
                intent = llm_intent
                confidence = 0.8
                logger.info("router → LLM fallback classified as %r", intent)
        except Exception:
            pass  # keep keyword result

    entities = _extract_entities(text)

    # ── determine missing fields ─────────────────────────────────────────
    missing: list[str] = []

    if intent in ("activo", "alerta", "hipotesis", "comparacion"):
        if "ticker" not in entities:
            missing.append("ticker")

    if intent == "alerta":
        if "condition" not in entities:
            missing.append("condition")
        if "target" not in entities:
            missing.append("target")

    if intent == "cartera":
        # Check if portfolio has been uploaded previously (heuristic)
        pass

    logger.info(
        "router → intent=%r confidence=%.2f entities=%r missing=%r",
        intent,
        confidence,
        entities,
        missing,
    )

    return {
        "intent": intent,
        "intent_confidence": confidence,
        "extracted_entities": entities,
        "missing_fields": missing,
    }


def ask_missing_node(state: AgentState) -> dict[str, Any]:
    """Compose a natural-language question asking for one missing field.

    The message is returned as an ``AIMessage`` so the user can reply
    and the graph can be invoked again with the updated state.
    """
    missing = state.get("missing_fields", [])
    if not missing:
        return {}

    field = missing[0]
    field_messages: dict[str, str] = {
        "ticker": "¿Qué ticker querés analizar? (ej: META, AAPL, GGAL)",
        "timeframe": "¿En qué timeframe querés el análisis? (diario, semanal, mensual)",
        "condition": "¿Qué condición querés para la alerta? (ej: mayor a $100)",
        "target": "¿A qué precio objetivo querés configurar la alerta?",
    }

    msg = field_messages.get(field, f"Falta el dato '{field}'. ¿Me lo podés dar?")
    logger.info("ask_missing → field=%r message=%r", field, msg)

    return {"messages": [AIMessage(content=msg)]}


def retrieve_node(state: AgentState) -> dict[str, Any]:
    """Search ChromaDB with the latest user query and store top-k results.

    Requires the ChromaDB HTTP service to be running.
    Falls back to an empty list on error so the graph can still proceed.
    """
    human_msgs = [m for m in state["messages"] if isinstance(m, HumanMessage)]
    query = human_msgs[-1].content if human_msgs else ""
    if not isinstance(query, str) or not query.strip():
        return {"retrieved_docs": []}

    try:
        from retrieval.embedder import get_embedder
        from retrieval.vector_store import search

        embedder = get_embedder()
        docs = search(query, embedder, k=settings.RETRIEVAL_K)

        # ── rerank if available ──────────────────────────────────────────
        try:
            from ranking.reranker import rerank

            docs = rerank(query, docs, top_k=settings.RERANK_TOP_K)
        except Exception:
            logger.debug("Reranker unavailable — using raw retrieval results")

        logger.info("retrieve → %d docs for query %.60r", len(docs), query)
        return {"retrieved_docs": docs}
    except Exception as exc:
        logger.warning("retrieve → failed (ChromaDB may be down): %s", exc)
        return {"retrieved_docs": []}


def tool_executor_node(state: AgentState) -> dict[str, Any]:
    """Dispatch the correct MCP tool(s) based on the resolved intent.

    Tool results are stored as ``tool_results``; failures increment
    ``retry_count`` and produce an error entry.
    """
    intent = state.get("intent", "")
    entities = state.get("extracted_entities", {})
    user_id = settings.DEMO_USER_ID
    results: list[dict[str, Any]] = []
    retry_count = state.get("retry_count", 0)

    if retry_count >= settings.MAX_RETRY_COUNT:
        logger.info("tool_executor → retry cap reached; skipping tool calls")
        return {"tool_results": results}

    try:
        from adaptadores_mcp.mcp_server import call_tool

        if intent == "activo":
            ticker = entities.get("ticker", "META")
            timeframe = entities.get("timeframe", "1d")
            results.append(call_tool("get_quote", {"ticker": ticker, "user_id": user_id}))
            results.append(call_tool("calculate_indicators", {"ticker": ticker, "timeframe": timeframe, "user_id": user_id}))

        elif intent == "cartera":
            results.append(call_tool("get_portfolio", {"user_id": user_id}))
            results.append(call_tool("calculate_portfolio_allocation", {"user_id": user_id}))
            results.append(call_tool("analyze_concentration", {"user_id": user_id, "threshold": settings.CONCENTRATION_THRESHOLD}))

        elif intent == "alerta":
            ticker = entities.get("ticker", "")
            condition = entities.get("condition", ">")
            target = entities.get("target", 0)
            results.append(call_tool("create_alert", {
                "ticker": ticker, "condition": condition,
                "target_price": target, "user_id": user_id,
            }))

        elif intent == "hipotesis":
            ticker = entities.get("ticker", "")
            prediction = entities.get("prediction", "neutral")
            target = entities.get("target_price", 0)
            rationale = entities.get("rationale", "")
            results.append(call_tool("create_thesis", {
                "ticker": ticker, "prediction": prediction,
                "target_price": target, "rationale": rationale, "user_id": user_id,
            }))

        elif intent == "comparacion":
            tickers = re.findall(r"\b([A-Z]{1,5})\b", str(state["messages"][-1].content) if state["messages"] else "")
            if len(tickers) >= 2:
                results.append(call_tool("compare_instruments", {
                    "ticker_a": tickers[0], "ticker_b": tickers[1], "user_id": user_id,
                }))

        elif intent in ("contexto",):
            # No tool needed — the user provided the context directly
            results.append({"ok": True, "data": "contexto_provisto", "error": None, "meta": {}})

    except Exception as exc:
        logger.exception("tool_executor → unhandled error")
        retry_count += 1
        results.append({"ok": False, "data": None, "error": str(exc), "meta": {}})

    # ── detect failures and increment retries ────────────────────────────
    failed = any(not r.get("ok") for r in results)
    if failed:
        retry_count += 1
        logger.warning("tool_executor → %d failures; retry_count=%d", sum(1 for r in results if not r.get("ok")), retry_count)

    logger.info("tool_executor → intent=%r results=%d failed=%r", intent, len(results), failed)
    return {"tool_results": results, "retry_count": retry_count}


def generate_node(state: AgentState) -> dict[str, Any]:
    """Produce a draft answer using the LLM, retrieved docs, and tool results.

    The generated text is stored as ``draft_answer``; evidence validation
    happens in the next node.

    Phase 6: for ``activo`` intent, integrates LLM-driven scenario generation
    using the OpenCode Go API.  Falls back to the built-in scenario generator
    when the LLM key is not configured.
    """
    intent = state.get("intent", "contexto")
    docs = state.get("retrieved_docs", [])
    tool_results = state.get("tool_results", [])
    entities = state.get("extracted_entities", {})

    # ── educativa / comparison: answer from retrieved docs ──────────────
    if intent in ("educativa", "comparacion") and docs:
        context = "\n\n".join(
            f"[source: {d.metadata.get('source', 'desconocido')}, "
            f"page {d.metadata.get('page', '?')}]\n{d.page_content}"
            for d in docs[:settings.RERANK_TOP_K]
        )

        human_msgs = [m for m in state["messages"] if isinstance(m, HumanMessage)]
        question = human_msgs[-1].content if human_msgs else ""

        system = (
            "Sos InverTranca AI, un asistente educativo para inversores argentinos. "
            "Respondé en español. Citá las fuentes entre corchetes: [source: archivo, page N]. "
            "Si la respuesta no está en los fragmentos, decí claramente: "
            "'No encontré evidencia en el material del curso para responder eso.'."
        )
        draft = _call_llm(
            prompt=f"Fragmentos del curso:\n\n{context}\n\nPregunta: {question}",
            system=system,
        )
        return {"draft_answer": draft}

    # ── activo: scenario generation via LLM ────────────────────────────
    if intent == "activo" and tool_results:
        ticker = entities.get("ticker", "")
        # Extract indicator data from the first successful tool result
        indicators: dict[str, Any] = {}
        for tr in tool_results:
            if tr.get("ok") and isinstance(tr.get("data"), dict):
                data = tr["data"]
                if "ema_20" in data:
                    indicators = data
                    break

        if indicators and ticker:
            try:
                from orquestacion.cedears import resolve_ticker
                from orquestacion.scenarios import generate_scenarios, is_rag_available

                us_ticker, company = resolve_ticker(ticker)
                scenarios_data = generate_scenarios(us_ticker, indicators)
                rag_available = is_rag_available()
                label_note = (
                    "" if rag_available
                    else "\n⚠️ **Este análisis es un borrador — no fue verificado con el material del curso.**"
                )

                # Build a structured prompt for the LLM
                scenario_prompt = _format_scenario_prompt(
                    ticker=ticker,
                    company=company,
                    scenarios_data=scenarios_data,
                    label_note=label_note,
                )
                system = (
                    "Sos InverTranca AI, un asistente educativo para inversores argentinos. "
                    "Generá escenarios como HIPÓTESIS educativas, nunca recomendaciones de inversión. "
                    "Respondé en español, con formato claro para tarjetas de Chainlit. "
                    "Incluí siempre un disclaimer de que esto es análisis educativo, no asesoramiento financiero."
                )
                draft = _call_llm(prompt=scenario_prompt, system=system)
                return {"draft_answer": draft}
            except ValueError as exc:
                # Ticker not in whitelist
                return {"draft_answer": str(exc)}
            except Exception as exc:
                logger.warning("Scenario generation failed: %s — falling back", exc)

    # ── cartera / other tool results: format for LLM ────────────────────
    if tool_results:
        parts: list[str] = []
        for tr in tool_results:
            if tr.get("ok") and tr.get("data"):
                data = tr["data"]
                if isinstance(data, dict):
                    parts.append(_summarise_tool_data(data))
                elif isinstance(data, list):
                    parts.append(f"{len(data)} elementos obtenidos.")
                else:
                    parts.append(str(data)[:settings.MAX_TOOL_OUTPUT_TOKENS])
            elif not tr.get("ok"):
                parts.append(f"[Error: {tr.get('error', 'desconocido')}]")

        summary = "\n".join(parts)
        ticker = entities.get("ticker", "")
        system = (
            "Sos InverTranca AI, un asistente educativo para inversores argentinos. "
            "Resumí estos datos en español de forma clara, sin dar consejos de inversión. "
            "Etiquetá los escenarios como hipótesis. Respondé en formato markdown."
        )
        prompt = (
            f"Datos obtenidos:\n{summary}\n\n"
            f"{'Ticker: ' + ticker + '.' if ticker else ''}"
        )
        draft = _call_llm(prompt=prompt, system=system)
        return {"draft_answer": draft}

    # ── alerta / hipotesis / contexto: simple confirmation ──────────────
    return {"draft_answer": "Procesado."}


def _format_scenario_prompt(
    ticker: str,
    company: str,
    scenarios_data: dict[str, Any],
    label_note: str = "",
) -> str:
    """Format scenario data into a structured LLM prompt for Chainlit cards.

    Produces a prompt that asks the LLM to generate clean markdown suitable
    for Chainlit's ``cl.Message`` elements.
    """
    indicators = scenarios_data.get("indicators_summary", {})
    scenarios = scenarios_data.get("scenarios", [])

    lines = [
        f"Generá un análisis educativo de escenarios técnicos para {ticker} ({company}).",
        f'{label_note or ""}',
        "",
        "**Indicadores técnicos:**",
        f"- EMA 20: {indicators.get('ema_20', 'N/D')}",
        f"- EMA 50: {indicators.get('ema_50', 'N/D')}",
        f"- EMA 200: {indicators.get('ema_200', 'N/D')}",
        f"- RSI 14: {indicators.get('rsi_14', 'N/D')}",
        f"- ATR 14: {indicators.get('atr_14', 'N/D')}",
        f"- Tendencia: {indicators.get('trend', 'N/D')}",
        f"- Momentum: {indicators.get('momentum', 'N/D')}",
    ]

    macd = indicators.get("macd_signal", "")
    if macd:
        lines.append(f"- {macd}")
    lines.append(f"- Fecha de cálculo: {indicators.get('calc_date', 'N/D')}")
    lines.append("")

    for i, s in enumerate(scenarios, 1):
        emoji = {"alcista": "📈", "base": "📊", "bajista": "📉"}.get(s["type"], "➡️")
        lines.append(f"**Escenario {i}: {emoji} {s['type'].upper()}**")
        lines.append(f"- Tesis: {s['thesis']}")
        lines.append(f"- Confirmación necesaria: {s['confirmation']}")
        lines.append(f"- Invalidación: {s['invalidation']}")
        lines.append(f"- Riesgo máximo estimado: {s['risk_max']}")
        lines.append(f"- Objetivo: {s['objective']}")
        lines.append(f"- Impacto en cartera: {s['portfolio_impact']}")
        lines.append("")

    lines.append(
        "⚠️ **Disclaimer**: Esto es una hipótesis educativa basada en indicadores "
        "técnicos. No es una recomendación de compra ni venta. Los escenarios "
        "representan posibilidades, no certezas."
    )

    return "\n".join(lines)


def _summarise_tool_data(data: dict[str, Any], max_keys: int = 12) -> str:
    """Collapse a tool-result dict into a compact summary string.

    Skips very large values to stay under token budgets.
    """
    lines: list[str] = []
    for k, v in list(data.items())[:max_keys]:
        if isinstance(v, (int, float, str)):
            val_str = str(v)
            if len(val_str) > 200:
                val_str = val_str[:197] + "..."
            lines.append(f"- {k}: {val_str}")
        elif isinstance(v, list):
            lines.append(f"- {k}: [{len(v)} elementos]")
        else:
            lines.append(f"- {k}: <resumen omitido>")
    return "\n".join(lines)


def evidence_gate_node(state: AgentState) -> dict[str, Any]:
    """Check whether the draft answer contains citations or a 'no evidence'
    disclaimer.  Routes back to ``generate`` on failure (up to 2 retries).

    Phase 6: intents like ``activo`` and ``cartera`` pass through when
    they contain tool data (they don't need PDF citations).  Only
    ``educativa`` and ``comparacion`` require citation validation.
    """
    draft = state.get("draft_answer", "")
    intent = state.get("intent", "")
    retry_count = state.get("retry_count", 0)

    # ── intents that don't require RAG citations ────────────────────────
    if intent in ("activo", "cartera", "contexto", "alerta", "hipotesis"):
        if draft.strip() and draft.strip() != "Procesado.":
            logger.info("evidence_gate → passed (non-RAG intent=%r)", intent)
            return {"evidence_passed": True}

    # An evidence citation looks like [source: ..., page N]
    has_citation = bool(re.search(r"\[source:\s*.+?,\s*page\s*\d+\]", draft, re.IGNORECASE))
    has_disclaimer = "no encontré evidencia" in draft.lower() or "sin evidencia" in draft.lower()

    if has_citation or has_disclaimer:
        logger.info("evidence_gate → passed (citation=%r disclaimer=%r)", has_citation, has_disclaimer)
        return {"evidence_passed": True}

    if retry_count >= settings.MAX_RETRY_COUNT:
        fallback = (
            "No encontré evidencia en el material del curso para responder eso. "
            "Probá reformulando la pregunta o consultá el material original."
        )
        logger.info("evidence_gate → exhausted (retry_count=%d); fallback", retry_count)
        return {"evidence_passed": False, "final_answer": fallback}

    logger.info("evidence_gate → fail (retry_count=%d → %d)", retry_count, retry_count + 1)
    return {"evidence_passed": False, "retry_count": retry_count + 1}


def respond_node(state: AgentState) -> dict[str, Any]:
    """Produce the final AIMessage from ``final_answer`` or ``draft_answer``."""
    answer = state.get("final_answer") or state.get("draft_answer") or "No pude generar una respuesta."
    return {"messages": [AIMessage(content=answer)]}
