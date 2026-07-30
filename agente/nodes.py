"""Nodos del agente LangGraph — una función por transición de estado del grafo.

Cada nodo lee ``AgentState`` y devuelve una actualización parcial del estado
que el runtime de LangGraph mergea de vuelta en el estado compartido.

El routing de intenciones (§5.1), la orquestación de herramientas (§5.3),
el evidence gate (§5.4) y el manejo de reintentos (§5.5) viven acá.

La Fase 6 agrega integración con LLM mediante un cliente compatible con OpenAI
para generación de escenarios y fallback opcional del router con baja confianza.
"""

from __future__ import annotations

import json
import logging
import re
import time
from functools import lru_cache
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from openai import OpenAI

from agente.state import AgentState
from config.settings import settings
from observabilidad import trace_span

logger = logging.getLogger(__name__)

# ── cliente de LLM (singleton lazy) ───────────────────────────────────────

_llm_client: OpenAI | None = None


def _get_llm() -> OpenAI:
    """Devuelve (o crea) un cliente compatible con OpenAI apuntando al
    endpoint configurado de OpenCode Go."""
    global _llm_client
    if _llm_client is None:
        _llm_client = OpenAI(
            api_key=settings.OPENAI_API_KEY,
            base_url=settings.OPENAI_BASE_URL,
        )
        logger.info("LLM client initialised → %s", settings.OPENAI_BASE_URL)
    return _llm_client


def _call_llm(prompt: str, system: str = "", max_tokens: int | None = None) -> tuple[str, int]:
    """Envía un prompt al LLM y devuelve la respuesta de texto más el uso de tokens.

    Args:
        prompt: El prompt de usuario/contenido.
        system: Mensaje de sistema opcional.
        max_tokens: Sobreescribe ``settings.LLM_MAX_TOKENS``.

    Returns:
        Una tupla de (texto generado, tokens totales consumidos). En caso de error,
        devuelve el prompt original y 0 tokens.
    """
    if not settings.OPENAI_API_KEY:
        return prompt, 0  # no-op cuando no hay key configurada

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
        total_tokens = response.usage.total_tokens if response.usage else 0
        logger.info("LLM call → %d tokens used", total_tokens)
        return content, total_tokens
    except Exception as exc:
        logger.warning("LLM call failed (%s) — falling back to prompt", exc)
        time.sleep(0.5)  # breve backoff
        return prompt, 0

# ── mapeo de keywords por intención (camino rápido, sin llamada al LLM) ───

_INTENT_KEYWORDS: dict[str, list[str]] = {
    "educativa": [
        "qué es", "que es", "cómo funciona", "como funciona", "definición",
        "definicion", "explicame", "explicá", "explica", "qué significa",
        "curso", "material", "documento", "documentos", "apunte", "apuntes",
        "para qué sirve", "cuándo", "listame", "listá", "lista",
        "cuáles son", "cuales son", "cuál es", "cual es",
        "instrumentos", "renta fija", "renta variable", "bonos", "acciones",
        "cedears", "fondos", "fci", " caución", "caucion", "mep", "dolar",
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
        # Sin "diario"/"semanal"/"mensual": son marcos temporales, no
        # intención. Solo significan algo junto a un ticker, y sueltos
        # arrastraban preguntas del curso ("explicame el análisis técnico
        # semanal") hacia el análisis de activos. _extract_entities los
        # sigue leyendo como timeframe cuando corresponde.
        "analizá", "analiza", "ticker", "indicadores", "cotización",
        "cotizacion", "precio de", "cuánto está", "cuanto esta",
        "escenario", "análisis técnico",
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


@lru_cache(maxsize=None)
def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    """Compila una keyword como palabra completa.

    Se cachea porque el router recorre todas las keywords en cada mensaje.
    """
    return re.compile(rf"\b{re.escape(keyword.strip())}\b")


def _rule_router(text: str) -> tuple[str, float]:
    """Clasificador de intención basado en keywords — camino rápido que ahorra una llamada al LLM.

    Las keywords se buscan como palabras completas, no como subcadenas. Con
    ``in`` a secas, ``"precio de"`` coincidía dentro de ``"precio del"``, así
    que un documento llamado "Precio del Bono y Medición del Rendimiento"
    puntuaba para ``activo`` y una consulta sobre el material terminaba en
    análisis de activos.

    El daño no era solo el intent equivocado: un match espurio devuelve
    confianza 1.0, y con eso ``router_node`` da por cerrada la clasificación
    y nunca llega al fallback por LLM ni al default educativo que existen
    justamente para los casos dudosos. Sin la coincidencia falsa, esos
    mensajes vuelven a ese camino.

    Devuelve (intención, confianza) donde la confianza es 1.0 para un match
    por keyword y 0.0 cuando no hay coincidencias.
    """
    lower = text.lower()
    scores: dict[str, int] = {}
    for intent, keywords in _INTENT_KEYWORDS.items():
        matched = sum(1 for kw in keywords if _keyword_pattern(kw).search(lower))
        if matched:
            scores[intent] = matched

    if not scores:
        return "", 0.0

    best = max(scores, key=lambda k: scores[k])  # type: ignore[arg-type]
    return best, 1.0


# Siglas del vocabulario financiero que NUNCA son tickers. Sin esto, el
# patrón de mayúsculas las confunde con símbolos cotizables: una pregunta
# sobre la TIR o el dólar MEP arrastra un ticker inexistente hacia las
# herramientas de cotización. Solo hace falta listar las de 5 letras o
# menos, que es lo que el patrón captura.
_NON_TICKER_ACRONYMS: frozenset[str] = frozenset({
    # rendimiento y tasas
    "TIR", "TNA", "TEA", "CFT", "ROE", "ROI", "PER",
    # dólar e inflación
    "MEP", "CCL", "CER", "UVA", "IPC", "USD", "ARS", "EUR",
    # instrumentos y vehículos
    "FCI", "FCIS", "ETF", "ETFS", "ADR", "ADRS", "ON", "ONS", "LECAP",
    # organismos y mercado
    "BCRA", "CNV", "BYMA", "ALYC", "AFIP", "PBI", "IVA",
    # formas societarias y varios
    "PYME", "SA", "SRL", "SAS", "DDJJ", "MM",
})


def _extract_entities(text: str) -> dict[str, Any]:
    """Extrae ticker, timeframe, condición y otros slots estructurados
    del mensaje del usuario con heurísticas simples de regex.

    Devuelve un dict; los slots faltantes están ausentes (no ``None``).
    """
    entities: dict[str, Any] = {}
    lower = text.lower()

    # ── ticker: 1-5 letras mayúsculas, salteando siglas del dominio ──────
    # El patrón por sí solo toma cualquier sigla en mayúsculas, así que
    # "¿Qué es un FCI?" o un título como "TIR Aplicada" quedaban como
    # ticker=FCI / ticker=TIR y el mensaje terminaba en el camino de
    # análisis de activos en vez de la búsqueda en el material.
    for candidate in re.findall(r"\b([A-Z]{1,5})\b", text):
        if candidate not in _NON_TICKER_ACRONYMS:
            entities["ticker"] = candidate
            break

    # ── timeframe ───────────────────────────────────────────────────────
    if any(w in lower for w in ("diario", "diaria", "daily", "1d")):
        entities["timeframe"] = "1d"
    elif any(w in lower for w in ("semanal", "semana", "weekly", "1wk")):
        entities["timeframe"] = "1wk"
    elif any(w in lower for w in ("mensual", "mes", "monthly", "1mo")):
        entities["timeframe"] = "1mo"

    # ── condición / objetivo para alertas ─────────────────────────────────
    cond_match = re.search(r"(mayor|superior|por encima|por debajo|menor|inferior)\s+(?:a|de)\s*\$?(\d+[\.,]?\d*)", lower)
    if cond_match:
        direction = cond_match.group(1)
        if direction in ("mayor", "superior", "por encima"):
            entities["condition"] = ">"
        else:
            entities["condition"] = "<"
        entities["target"] = float(cond_match.group(2).replace(",", "."))

    # ── predicción para tesis ───────────────────────────────────────────
    if any(w in lower for w in ("alcista", "bullish", "va a subir")):
        entities["prediction"] = "bullish"
    elif any(w in lower for w in ("bajista", "bearish", "va a bajar")):
        entities["prediction"] = "bearish"
    elif any(w in lower for w in ("neutral", "lateral")):
        entities["prediction"] = "neutral"
    target_match = re.search(r"(?:precio objetivo|target)\s*(?:de)?\s*\$?(\d+[\.,]?\d*)", lower)
    if target_match:
        entities["target_price"] = float(target_match.group(1).replace(",", "."))

    # ── justificación ───────────────────────────────────────────────────
    rationale_match = re.search(r"(?:porque|por que|razón|razon|motivo)\s*:?\s*(.+)", lower)
    if rationale_match:
        entities["rationale"] = rationale_match.group(1).strip()[:settings.MAX_RATIONALE_TOKENS]

    return entities


# ── nodos ─────────────────────────────────────────────────────────────────


def router_node(state: AgentState) -> dict[str, Any]:
    """Clasifica el último mensaje humano y enruta según corresponda.

    Usa primero heurísticas de keywords; hace fallback a ``contexto`` cuando
    no hay coincidencias. Setea ``intent``, ``extracted_entities`` y
    ``missing_fields`` en el estado.
    """
    human_msgs = [m for m in state["messages"] if isinstance(m, HumanMessage)]
    if not human_msgs:
        return {}

    text = human_msgs[-1].content if hasattr(human_msgs[-1], "content") else str(human_msgs[-1])
    if not isinstance(text, str) or not text.strip():
        return {}

    with trace_span("router_node", {"message_preview": text[:80]}):
        intent, confidence = _rule_router(text)

        # ── fallback a LLM para clasificación de baja confianza ───────────
        if (intent == "" or confidence < settings.INTENT_CONFIDENCE_THRESHOLD) and settings.OPENAI_API_KEY:
            try:
                llm_intent, _ = _call_llm(
                    prompt=f"Clasificá la intención de este mensaje en UNA sola palabra: "
                    f"educativa, activo, cartera, alerta, hipotesis, comparacion, contexto. "
                    f"Mensaje: {text}",
                    system="Sos un clasificador de intenciones. Respondé solo con la palabra exacta.",
                    max_tokens=64,
                )
                llm_intent = llm_intent.strip().lower().rstrip(".")
                valid = {"educativa", "activo", "cartera", "alerta", "hipotesis", "comparacion", "contexto"}
                if llm_intent in valid:
                    intent = llm_intent
                    confidence = 0.8
                    logger.info("router → LLM fallback classified as %r", intent)
            except Exception:
                pass  # mantiene el resultado por keywords

        # Default a educativa para preguntas generales del curso cuando no hay match
        if not intent:
            intent = "educativa"
            confidence = 0.5
            logger.info("router → no keyword match; defaulting to educativa")

        entities = _extract_entities(text)

        # ── determina campos faltantes ────────────────────────────────────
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
            # Chequea si la cartera fue subida previamente (heurística)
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
    """Compone una pregunta en lenguaje natural pidiendo un campo faltante.

    El mensaje se devuelve como ``AIMessage`` para que el usuario pueda responder
    y el grafo se invoque de nuevo con el estado actualizado.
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
    """Busca en ChromaDB con la última consulta del usuario y almacena los top-k resultados.

    Requiere que el servicio HTTP de ChromaDB esté corriendo.
    Hace fallback a lista vacía ante errores para que el grafo pueda continuar.
    """
    human_msgs = [m for m in state["messages"] if isinstance(m, HumanMessage)]
    query = human_msgs[-1].content if human_msgs else ""
    if not isinstance(query, str) or not query.strip():
        return {"retrieved_docs": []}

    with trace_span("retrieve_node", {"query_preview": query[:80], "k": settings.RETRIEVAL_K}):
        try:
            from retrieval.embedder import get_embedder
            from retrieval.vector_store import search

            embedder = get_embedder()
            docs = search(query, embedder, k=settings.RETRIEVAL_K)

            # ── re-rankea si está disponible ──────────────────────────────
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
    """Despacha las herramientas MCP correctas según la intención resuelta.

    Los resultados de las herramientas se guardan como ``tool_results``; los fallos
    incrementan ``retry_count`` y producen una entrada de error.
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
            # No hace falta tool — el usuario proporcionó el contexto directamente
            results.append({"ok": True, "data": "contexto_provisto", "error": None, "meta": {}})

    except Exception as exc:
        logger.exception("tool_executor → unhandled error")
        retry_count += 1
        results.append({"ok": False, "data": None, "error": str(exc), "meta": {}})

    # ── detecta fallos e incrementa reintentos ──────────────────────────
    failed = any(not r.get("ok") for r in results)
    if failed:
        retry_count += 1
        logger.warning("tool_executor → %d failures; retry_count=%d", sum(1 for r in results if not r.get("ok")), retry_count)

    logger.info("tool_executor → intent=%r results=%d failed=%r", intent, len(results), failed)
    return {"tool_results": results, "retry_count": retry_count}


def generate_node(state: AgentState) -> dict[str, Any]:
    """Produce un borrador de respuesta usando el LLM, documentos recuperados y resultados de tools.

    El texto generado se guarda como ``draft_answer``; la validación de evidencia
    ocurre en el nodo siguiente.

    Fase 6: para la intención ``activo``, integra generación de escenarios
    impulsada por LLM usando la API de OpenCode Go. Hace fallback al generador
    de escenarios built-in cuando la key del LLM no está configurada.
    """
    intent = state.get("intent", "contexto")
    docs = state.get("retrieved_docs", [])
    tool_results = state.get("tool_results", [])
    entities = state.get("extracted_entities", {})

    with trace_span("generate_node", {"intent": intent, "tool_results": len(tool_results)}):
        # ── educativa / comparación: responde desde documentos recuperados ─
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
                "Respondé en español con un párrafo fluido y natural, como si le explicaras a alguien que está estudiando el tema. "
                "No uses listas con viñetas a menos que sea estrictamente necesario para organizar conceptos complejos. "
                "Incluí las fuentes al final de la respuesta en una sección 'Fuentes:' con el formato [source: archivo, page N]. "
                "Si la respuesta no está en los fragmentos, decí claramente: "
                "'No encontré evidencia en el material cargado para responder eso.' ."
            )
            draft, tokens = _call_llm(
                prompt=f"Fragmentos del material:\n\n{context}\n\nPregunta: {question}",
                system=system,
            )
            return {"draft_answer": draft, "token_usage": tokens}

        # ── activo: generación de escenarios vía LLM ───────────────────────
        if intent == "activo" and tool_results:
            ticker = entities.get("ticker", "")
            # Extrae datos de indicadores del primer resultado de tool exitoso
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
                        else "\n⚠️ **Este análisis es un borrador — no fue verificado con el material cargado.**"
                    )

                    # Arma un prompt estructurado para el LLM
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
                    draft, tokens = _call_llm(prompt=scenario_prompt, system=system)
                    return {"draft_answer": draft, "token_usage": tokens}
                except ValueError as exc:
                    # Ticker no está en la whitelist
                    return {"draft_answer": str(exc)}
                except Exception as exc:
                    logger.warning("Scenario generation failed: %s — falling back", exc)

        # ── cartera / otros resultados de tools: formatea para el LLM ────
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

            if intent == "cartera":
                system = (
                    "Sos InverTranca AI, un asistente educativo para inversores argentinos. "
                    "Interpretá la cartera como una foto actual de posiciones netas: cada ticker "
                    "suma sus compras (monto negativo) y ventas (monto positivo), y solo se muestran "
                    "los tickers con posición neta distinta de cero. "
                    "Incluí obligatoriamente: top 5 posiciones con su porcentaje sobre el total, "
                    "desglose por clase de activo (Bonos, Cedears, Fondos, Acciones), "
                    "advertencias concretas de concentración si algún ticker supera el umbral, "
                    "y la moneda principal. No des consejos de inversión ni recomendaciones de compra/venta; "
                    "etiquetá cualquier escenario como hipótesis educativa. Respondé en español, "
                    "en formato markdown."
                )
            else:
                system = (
                    "Sos InverTranca AI, un asistente educativo para inversores argentinos. "
                    "Resumí estos datos en español de forma clara, sin dar consejos de inversión. "
                    "Etiquetá los escenarios como hipótesis. Respondé en formato markdown."
                )
            prompt = (
                f"Datos obtenidos:\n{summary}\n\n"
                f"{'Ticker: ' + ticker + '.' if ticker else ''}"
            )
            draft, tokens = _call_llm(prompt=prompt, system=system)
            return {"draft_answer": draft, "token_usage": tokens}

        # ── alerta / hipotesis / contexto: confirmación simple ────────────
        return {"draft_answer": "Procesado.", "token_usage": 0}


def _format_scenario_prompt(
    ticker: str,
    company: str,
    scenarios_data: dict[str, Any],
    label_note: str = "",
) -> str:
    """Formatea datos de escenarios en un prompt estructurado para LLM, pensado para tarjetas de Chainlit.

    Produce un prompt que le pide al LLM generar markdown limpio adecuado
    para los elementos ``cl.Message`` de Chainlit.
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
    """Colapsa un dict de resultado de tool en un resumen compacto y amigable para LLM.

    Preserva valores reales para dicts anidados y listas (top-N, flags, etc.)
    manteniéndose bajo los presupuestos de tokens. Los dicts se ordenan por valor
    descendente; las listas de dicts muestran campos clave; los valores simples se
    conservan textualmente.
    """

    def _truncate(text: str, limit: int = 600) -> str:
        if len(text) > limit:
            return text[: limit - 3] + "..."
        return text

    def _numeric_key(item: tuple[str, Any]) -> float:
        try:
            return float(item[1])  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return 0.0

    def _fmt_dict(value: dict[str, Any], limit: int = 600) -> str:
        items = sorted(value.items(), key=_numeric_key, reverse=True)[:10]
        parts = [f"{k} {v}" for k, v in items]
        return _truncate(", ".join(parts), limit)

    def _fmt_list_of_dicts(value: list[dict[str, Any]], limit: int = 600) -> str:
        parts: list[str] = []
        for item in value[:10]:
            if isinstance(item, dict):
                ticker = item.get("ticker", "")
                monto = item.get("monto", "")
                pct = item.get("pct", "")
                if ticker and monto != "" and pct != "":
                    parts.append(f"{ticker} ${monto:,.0f} ({pct}%)")
                elif ticker and pct != "":
                    parts.append(f"{ticker} ({pct}%)")
                else:
                    parts.append(", ".join(f"{kk} {vv}" for kk, vv in item.items()))
            else:
                parts.append(str(item))
        return _truncate(", ".join(parts), limit)

    def _fmt_simple_list(value: list[Any], limit: int = 600) -> str:
        return _truncate(", ".join(str(v) for v in value[:10]), limit)

    lines: list[str] = []
    for k, v in list(data.items())[:max_keys]:
        if isinstance(v, (int, float, str)):
            val_str = str(v)
            if len(val_str) > 200:
                val_str = val_str[:197] + "..."
            lines.append(f"- {k}: {val_str}")
        elif isinstance(v, dict):
            lines.append(f"- {k}: {_fmt_dict(v)}")
        elif isinstance(v, list) and v and isinstance(v[0], dict):
            lines.append(f"- {k}: {_fmt_list_of_dicts(v)}")  # type: ignore[arg-type]
        elif isinstance(v, list):
            lines.append(f"- {k}: {_fmt_simple_list(v)}")
        else:
            lines.append(f"- {k}: <resumen omitido>")
    return "\n".join(lines)


def evidence_gate_node(state: AgentState) -> dict[str, Any]:
    """Revisa si el borrador de respuesta contiene citas o un disclaimer de 'no hay evidencia'.
    En caso de fallo, vuelve a ``generate`` (hasta 2 reintentos).

    Fase 6: intenciones como ``activo`` y ``cartera`` pasan cuando contienen
    datos de tools (no necesitan citas de PDF). Solo ``educativa`` y
    ``comparacion`` requieren validación de citas.
    """
    draft = state.get("draft_answer", "")
    intent = state.get("intent", "")
    retry_count = state.get("retry_count", 0)

    with trace_span("evidence_gate_node", {"intent": intent, "retry_count": retry_count}):
        # ── intenciones que no requieren citas RAG ─────────────────────────
        if intent in ("activo", "cartera", "contexto", "alerta", "hipotesis"):
            if draft.strip() and draft.strip() != "Procesado.":
                logger.info("evidence_gate → passed (non-RAG intent=%r)", intent)
                return {"evidence_passed": True}

        # Una cita de evidencia se ve como [source: ..., page N]
        has_citation = bool(re.search(r"\[source:\s*.+?,\s*page\s*\d+\]", draft, re.IGNORECASE))
        has_disclaimer = "no encontré evidencia" in draft.lower() or "sin evidencia" in draft.lower()

        if has_citation or has_disclaimer:
            logger.info("evidence_gate → passed (citation=%r disclaimer=%r)", has_citation, has_disclaimer)
            return {"evidence_passed": True}

        if retry_count >= settings.MAX_RETRY_COUNT:
            fallback = (
                "No encontré evidencia en el material cargado para responder eso. "
                "Probá reformulando la pregunta o consultá el documento original."
            )
            logger.info("evidence_gate → exhausted (retry_count=%d); fallback", retry_count)
            return {"evidence_passed": False, "final_answer": fallback}

        logger.info("evidence_gate → fail (retry_count=%d → %d)", retry_count, retry_count + 1)
        return {"evidence_passed": False, "retry_count": retry_count + 1}


def respond_node(state: AgentState) -> dict[str, Any]:
    """Produce el AIMessage final a partir de ``final_answer`` o ``draft_answer``."""
    answer = state.get("final_answer") or state.get("draft_answer") or "No pude generar una respuesta."
    return {"messages": [AIMessage(content=answer)]}
