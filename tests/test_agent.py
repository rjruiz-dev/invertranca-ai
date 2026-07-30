"""End-to-end tests for the LangGraph cyclic agent (Phase 5).

Covers all seven intents, missing-data follow-up, evidence gate, and
the ``POST /chat`` API endpoint.  Uses a fixture graph without live
dependencies (ChromaDB / yfinance are mocked where needed).

Test organisation:
- Routing: intent classification per keyword set
- Missing-data: agent asks for ticker/timeframe when absent
- Evidence gate: citation check, fallback after retries
- API: /chat endpoint contract
"""

from __future__ import annotations

import datetime as dt
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from langchain_core.messages import AIMessage, HumanMessage

# ── imports ────────────────────────────────────────────────────────────────
from agente.graph_builder import build_graph
from agente.nodes import (
    _extract_entities,
    _rule_router,
    _summarise_tool_data,
    ask_missing_node,
    evidence_gate_node,
    generate_node,
    respond_node,
    retrieve_node,
    router_node,
    tool_executor_node,
)
from agente.persistence import delete_checkpoint, load_checkpoint, save_checkpoint
from agente.state import AgentState, fresh_state
from config.settings import settings


# ═══════════════════════════════════════════════════════════════════════════
# Fixtures
# ═══════════════════════════════════════════════════════════════════════════


def _stub_state(text: str = "", **overrides) -> AgentState:
    """Build a minimal ``AgentState`` with a single human message."""
    base = fresh_state(text)
    base["messages"] = [HumanMessage(content=text)] if text else []
    base.update(overrides)  # type: ignore[typeddict-item]
    return base


# Marks output as having come from the stubbed model. Production code never
# emits this string, so asserting on it proves the generation path ran the
# model rather than falling back — see the fixture below.
LLM_STUB_PREFIX = "[stub-llm]"

# Token count the stub reports. Any non-zero value works; a distinctive one
# makes it obvious in a failure message where the number came from.
LLM_STUB_TOKENS = 42


@pytest.fixture(autouse=True)
def stub_llm(request, monkeypatch):
    """Replace ``agente.nodes._call_llm`` with a deterministic stand-in.

    Without this, every test that invokes the graph or ``POST /chat``
    reaches the real model: the suite made paid API calls on each run and
    took over six minutes, with results that depended on what the model
    happened to answer.

    Worse, it passed either way. ``_call_llm`` returns the prompt verbatim
    when the call fails or no key is configured, and the assertions here
    look for substrings that the prompt already contains, so a completely
    dead model produced a green suite. Running with no API key was 12x
    faster and just as green.

    The stub returns the prompt behind :data:`LLM_STUB_PREFIX`. Keeping the
    prompt means the existing content assertions stay meaningful; the
    prefix is what lets a test tell a generated answer from the fallback,
    which nothing could do before.

    Tests marked ``real_llm_call`` opt out to exercise the real function —
    they must not perform network calls themselves.
    """
    if "real_llm_call" in request.keywords:
        return

    def _fake_call_llm(prompt: str, system: str = "", max_tokens: int | None = None):
        return f"{LLM_STUB_PREFIX} {prompt}", LLM_STUB_TOKENS

    monkeypatch.setattr("agente.nodes._call_llm", _fake_call_llm)


@pytest.fixture
def graph():
    """Return a compiled agent graph (in-memory checkpointer)."""
    return build_graph()


@pytest.fixture
def temp_db(monkeypatch):
    """Create a temporary SQLite database with the full schema."""
    schema_path = Path(__file__).resolve().parent.parent / "data" / "schema.sql"
    schema = schema_path.read_text(encoding="utf-8")

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.executescript(schema)
    conn.commit()
    conn.close()

    monkeypatch.setattr(settings, "SQLITE_PATH", db_path)
    yield db_path
    Path(db_path).unlink(missing_ok=True)


# ═══════════════════════════════════════════════════════════════════════════
# 5.1 — state & router
# ═══════════════════════════════════════════════════════════════════════════


class TestAgentState:
    """``fresh_state`` contract."""

    def test_defaults(self):
        state = fresh_state("hola")
        assert state["intent"] is None
        assert state["retry_count"] == 0
        assert state["evidence_passed"] is False
        assert state["token_usage"] == 0
        assert state["run_id"]  # non-empty UUID

    def test_messages_not_in_fresh(self):
        state = fresh_state("hola")
        assert state["messages"] == []


class TestRuleRouter:
    """Keyword-based intent classification."""

    @pytest.mark.parametrize("text,expected_intent", [
        ("¿Qué es una caución?", "educativa"),
        ("Explicame cómo funciona el mercado", "educativa"),
        ("Definición de FCI", "educativa"),
        ("Analizá META", "activo"),
        ("¿Cuánto está AAPL?", "activo"),
        ("Quiero ver indicadores de TSLA", "activo"),
        ("Crear una alerta para GGAL mayor a 5000", "alerta"),
        ("Avisame cuando META baje de 200", "alerta"),
        ("Registrar hipótesis alcista para AAPL", "hipotesis"),
        ("Mi tesis es que MSFT va a bajar", "hipotesis"),
        ("Analizá mi cartera", "cartera"),
        ("¿Qué riesgos tiene mi portfolio?", "cartera"),
        ("Compará META vs AAPL", "comparacion"),
        ("Diferencia entre GGAL y AAPL", "comparacion"),
        ("Comparar GOOGL con MSFT", "comparacion"),
    ])
    def test_classify_correct_intent(self, text, expected_intent):
        intent, conf = _rule_router(text)
        assert intent == expected_intent
        assert conf == 1.0

    def test_unknown_returns_empty(self):
        intent, conf = _rule_router("hola cómo estás")
        assert intent == ""
        assert conf == 0.0

    @pytest.mark.parametrize("text", [
        "Precio del Bono y Medición del Rendimiento",  # "precio de" ⊄ "precio del"
        "El precio dentro de un rango",                 # "precio de" ⊄ "precio dentro"
    ])
    def test_keyword_does_not_match_inside_a_longer_word(self, text):
        """A keyword must not score by matching a fragment of another word.

        ``"precio de"`` used to match inside ``"precio del"``, scoring for
        activo on a document title and sending a question about course
        material to asset analysis.
        """
        intent, _ = _rule_router(text)

        assert intent != "activo"

    @pytest.mark.parametrize("text,expected", [
        ("Explicame el análisis técnico semanal", "educativa"),
        ("Explicame el rendimiento diario de un bono", "educativa"),
    ])
    def test_timeframe_alone_does_not_mean_asset_analysis(self, text, expected):
        """A timeframe is not an intent — it only qualifies a ticker.

        "diario"/"semanal"/"mensual" were activo keywords, so a question
        about course material that merely mentioned a period outscored
        educativa and went to asset analysis. _extract_entities still reads
        them as the timeframe slot when a ticker is present.
        """
        intent, _ = _rule_router(text)

        assert intent == expected

    def test_timeframe_still_qualifies_a_real_ticker(self):
        """Removing them as keywords must not break the ticker path."""
        assert _rule_router("Analizá META en diario")[0] == "activo"
        assert _extract_entities("Analizá META en diario").get("timeframe") == "1d"

    def test_spurious_match_no_longer_blocks_the_llm_fallback(self):
        """Without the false hit, confidence drops and the fallback can run.

        A keyword hit returns confidence 1.0, so router_node treats the
        classification as settled and never reaches the LLM fallback or the
        educativa default that exist for ambiguous input. The title below
        contains no real keyword, so it must score nothing.
        """
        from config.settings import settings as cfg

        intent, confidence = _rule_router(
            "Precio del Bono y Medición del Rendimiento"
        )

        assert intent == ""
        assert confidence < cfg.INTENT_CONFIDENCE_THRESHOLD

    @pytest.mark.parametrize("topic", [
        "03-06 - Precio del Bono y Medición del Rendimiento_ TIR Aplicada",
        "05-02 - Análisis técnico: escenarios semanales",
        "02-04 - Cotización de instrumentos",
    ])
    def test_topic_button_phrasing_routes_to_educativa(self, topic):
        """The /temas buttons must reach retrieval, whatever the PDF is called.

        The button used to send "Contame sobre <title>", which carries no
        educativa keyword — so the router classified on the title itself. A
        document named "Precio del Bono…" triggers the activo keyword
        "precio de" (it matches inside "precio del"), and the question about
        course material went to asset analysis. The current phrasing carries
        its own intent so the document name cannot override it.
        """
        intent, _ = _rule_router(f"Explicame este tema del material: {topic}")

        assert intent == "educativa"


class TestEntityExtraction:
    """Regex-based entity extraction from user messages."""

    def test_extract_ticker(self):
        entities = _extract_entities("Analizá META en diario")
        assert entities["ticker"] == "META"

    def test_extract_ticker_lowercase_input(self):
        entities = _extract_entities("precio de aapl por favor")
        assert entities.get("ticker") == "AAPL" or "aapl" not in entities

    def test_extract_timeframe_diario(self):
        entities = _extract_entities("Analizá META en diario")
        assert entities.get("timeframe") == "1d"

    def test_extract_timeframe_semanal(self):
        entities = _extract_entities("indicadores semanales de GOOGL")
        assert entities.get("timeframe") == "1wk"

    def test_extract_condition_target(self):
        entities = _extract_entities("Alerta cuando GGAL esté por encima de $5000")
        assert entities.get("condition") == ">"
        assert entities.get("target") == 5000.0

    def test_extract_prediction(self):
        entities = _extract_entities("Tesis alcista para META precio objetivo de 600")
        assert entities.get("prediction") == "bullish"
        assert entities.get("target_price") == 600.0

    def test_no_ticker_no_entity(self):
        entities = _extract_entities("hola cómo estás")
        assert "ticker" not in entities

    @pytest.mark.parametrize("text,acronym", [
        ("Explicame este tema del curso: TIR Aplicada", "TIR"),
        ("Contame sobre Dolar MEP", "MEP"),
        ("¿Qué es un FCI?", "FCI"),
        ("¿Qué es el CER y la UVA?", "CER"),
        ("¿Cómo funciona una LECAP?", "LECAP"),
        ("¿Qué es el CCL?", "CCL"),
        ("¿Qué diferencia hay entre un ETF y un ADR?", "ETF"),
    ])
    def test_domain_acronyms_are_not_tickers(self, text, acronym):
        """Financial acronyms must not be mistaken for tradable symbols.

        The uppercase pattern used to match any acronym, so asking about the
        TIR or the dólar MEP attached a bogus ticker to the state and pushed
        the message down the asset-analysis path instead of retrieval.
        """
        entities = _extract_entities(text)

        assert entities.get("ticker") != acronym

    @pytest.mark.parametrize("text,expected", [
        ("Analizá META en diario", "META"),
        ("¿Cuánto está AAPL?", "AAPL"),
        ("Comparar GOOGL con MSFT", "GOOGL"),
    ])
    def test_real_tickers_still_extracted(self, text, expected):
        """The acronym filter must not cost us actual symbols."""
        assert _extract_entities(text).get("ticker") == expected

    def test_acronym_skipped_but_later_ticker_found(self):
        """A domain acronym must not shadow a real ticker after it."""
        entities = _extract_entities("Con la TIR en mano, analizá GGAL")

        assert entities.get("ticker") == "GGAL"


class TestRouterNode:
    """``router_node`` reads state and sets intent + entities + missing_fields."""

    def test_sets_intent(self):
        state = _stub_state("¿Qué es una caución?")
        update = router_node(state)
        assert update["intent"] == "educativa"

    def test_sets_missing_ticker_for_activo(self):
        state = _stub_state("Analizá")  # no ticker
        update = router_node(state)
        assert update["intent"] == "activo"
        assert "ticker" in update["missing_fields"]

    def test_no_missing_when_ticker_present(self):
        state = _stub_state("Analizá META en diario")
        update = router_node(state)
        assert "ticker" not in update.get("missing_fields", [])

    def test_missing_for_alerta(self):
        state = _stub_state("Avisame cuando suba")
        update = router_node(state)
        assert update["intent"] == "alerta"
        missing = update.get("missing_fields", [])
        assert "ticker" in missing


# ═══════════════════════════════════════════════════════════════════════════
# 5.1 — nodes behaviour
# ═══════════════════════════════════════════════════════════════════════════


class TestAskMissingNode:
    def test_asks_for_ticker(self):
        state = _stub_state("Analizá", missing_fields=["ticker"])
        update = ask_missing_node(state)
        msgs = update.get("messages", [])
        assert len(msgs) == 1
        assert "ticker" in msgs[0].content.lower()

    def test_noop_when_no_missing(self):
        state = _stub_state("algo", missing_fields=[])
        update = ask_missing_node(state)
        assert update == {}


def _doc(content: str = "Una caución es una operación de corto plazo.") -> "Document":
    """Return a retrieved document with the metadata generate_node cites."""
    from langchain_core.documents import Document

    return Document(
        page_content=content,
        metadata={"source": "caución.pdf", "page": 3},
    )


class TestGenerateNode:
    def test_educativa_without_docs_does_not_generate(self):
        """No retrieved documents means no generation at all.

        ``generate_node`` only calls the model for educativa/comparacion
        when ``retrieved_docs`` is non-empty (agente/nodes.py:431);
        otherwise it short-circuits to a placeholder. This used to be
        asserted as "produces context", which read as coverage of the
        generation path while exercising none of it.
        """
        state = _stub_state("¿Qué es una caución?", intent="educativa")
        state["retrieved_docs"] = []

        update = generate_node(state)

        assert update["draft_answer"] == "Procesado."
        assert update["token_usage"] == 0

    def test_educativa_with_docs_produces_context(self):
        """With documents retrieved, the model runs and its output is used."""
        state = _stub_state("¿Qué es una caución?", intent="educativa")
        state["retrieved_docs"] = [_doc()]

        update = generate_node(state)

        assert LLM_STUB_PREFIX in update["draft_answer"]
        assert "caución.pdf" in update["draft_answer"]  # context reached the prompt
        assert update["token_usage"] == LLM_STUB_TOKENS

    def test_tool_results_formatted(self):
        state = _stub_state("Analizá META", intent="activo")
        state["tool_results"] = [{"ok": True, "data": {"ticker": "META", "price": 500.0}}]
        state["extracted_entities"] = {"ticker": "META"}
        update = generate_node(state)
        assert "META" in update["draft_answer"]
        assert "token_usage" in update

    def test_draft_comes_from_the_model_not_the_fallback(self):
        """The draft must be model output, not the prompt echoed back.

        ``_call_llm`` returns the prompt verbatim when the call fails, and
        the content assertions above look for substrings the prompt already
        contains — so they hold even when no generation happened. This is
        the one that fails if the model is never reached.
        """
        state = _stub_state("¿Qué es una caución?", intent="educativa")
        state["retrieved_docs"] = [_doc()]

        update = generate_node(state)

        assert LLM_STUB_PREFIX in update["draft_answer"]
        assert update["token_usage"] == LLM_STUB_TOKENS

    def test_token_usage_reflects_the_call(self):
        """A fallback reports 0 tokens; a real generation reports its usage."""
        state = _stub_state("Analizá META", intent="activo")
        state["tool_results"] = [{"ok": True, "data": {"ticker": "META"}}]
        state["extracted_entities"] = {"ticker": "META"}

        update = generate_node(state)

        assert update["token_usage"] > 0


@pytest.mark.real_llm_call
class TestCallLlmFallback:
    """``_call_llm``'s degradation contract — previously untested.

    The function returns the prompt verbatim with 0 tokens when it cannot
    reach the model. That behaviour keeps the agent responsive, but it also
    means the rest of the pipeline receives something answer-shaped that is
    not an answer, which is how a dead model produced a green suite. Pin it
    explicitly so the distinction is visible and cannot regress silently.

    Neither test performs network I/O: the first returns before any client
    is built, the second replaces the client factory with a raising stub.
    """

    def test_returns_prompt_when_no_api_key(self, monkeypatch):
        from agente.nodes import _call_llm

        monkeypatch.setattr(settings, "OPENAI_API_KEY", "")

        text, tokens = _call_llm("¿Qué es una caución?")

        assert text == "¿Qué es una caución?"
        assert tokens == 0

    def test_returns_prompt_when_the_call_raises(self, monkeypatch):
        from agente.nodes import _call_llm

        monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-not-real")
        monkeypatch.setattr(
            "agente.nodes._get_llm", MagicMock(side_effect=RuntimeError("api down"))
        )

        text, tokens = _call_llm("Analizá META")

        assert text == "Analizá META"
        assert tokens == 0


class TestSummariseToolData:
    """``_summarise_tool_data`` exposes real portfolio values, not generic counts."""

    def test_dict_shows_top_entries_sorted(self):
        data = {
            "by_ticker": {"VARIAS": 8.5, "S30S5": 12.1, "S15G5": 15.2, "OTHER": 3.0},
            "by_asset_class": {"bond": 62.3, "cedear": 25.1, "unknown": 12.6},
        }
        summary = _summarise_tool_data(data)
        assert "S15G5 15.2" in summary
        assert "S30S5 12.1" in summary
        assert "VARIAS 8.5" in summary
        assert "bond 62.3" in summary
        assert "<resumen omitido>" not in summary

    def test_list_of_dicts_shows_ticker_monto_pct(self):
        data = {
            "top_5": [
                {"ticker": "S15G5", "monto": 16450123.0, "pct": 15.2},
                {"ticker": "S30S5", "monto": 13120456.0, "pct": 12.1},
            ]
        }
        summary = _summarise_tool_data(data)
        assert "S15G5 $16,450,123 (15.2%)" in summary
        assert "S30S5 $13,120,456 (12.1%)" in summary

    def test_simple_list_shows_items(self):
        data = {"flags": ["S15G5 supera el 20%", "S30S5 supera el 20%"]}
        summary = _summarise_tool_data(data)
        assert "S15G5 supera el 20%" in summary
        assert "S30S5 supera el 20%" in summary
        assert "[2 elementos]" not in summary

    def test_simple_values_preserved(self):
        data = {"total": 12345.67, "count": 42, "currency": "USD"}
        summary = _summarise_tool_data(data)
        assert "total: 12345.67" in summary
        assert "count: 42" in summary
        assert "currency: USD" in summary

    def test_large_dict_truncated_to_top_ten(self):
        data = {"by_ticker": {f"T{i}": i for i in range(1, 25)}}
        summary = _summarise_tool_data(data)
        # Top 10 are shown, no T1-T14 (lowest values) should appear
        assert "T24" in summary
        assert "T15" in summary
        assert "T14" not in summary
        assert summary.count(",") == 9  # 10 items = 9 separators


class TestEvidenceGateNode:
    def test_pass_with_citation(self):
        state = _stub_state(
            draft_answer="La caución es... [source: caución.pdf, page 3]",
            retry_count=0,
        )
        update = evidence_gate_node(state)
        assert update["evidence_passed"] is True

    def test_pass_with_disclaimer(self):
        state = _stub_state(
            draft_answer="No encontré evidencia en el material",
            retry_count=0,
        )
        update = evidence_gate_node(state)
        assert update["evidence_passed"] is True

    def test_fail_no_citation(self):
        state = _stub_state(
            draft_answer="Las cauciones son instrumentos financieros.",
            retry_count=0,
        )
        update = evidence_gate_node(state)
        assert update["evidence_passed"] is False
        assert update["retry_count"] == 1

    def test_fallback_after_retries(self):
        state = _stub_state(
            draft_answer="Las cauciones son instrumentos del mercado de capitales.",
            retry_count=2,
        )
        update = evidence_gate_node(state)
        assert "final_answer" in update
        assert "evidencia" in update["final_answer"].lower()


class TestRespondNode:
    def test_returns_final_answer(self):
        state = _stub_state(final_answer="Respuesta final")
        update = respond_node(state)
        msgs = update.get("messages", [])
        assert msgs[0].content == "Respuesta final"

    def test_falls_back_to_draft(self):
        state = _stub_state(draft_answer="Borrador")
        update = respond_node(state)
        msgs = update.get("messages", [])
        assert msgs[0].content == "Borrador"


# ═══════════════════════════════════════════════════════════════════════════
# 5.2 — graph builder
# ═══════════════════════════════════════════════════════════════════════════


class TestGraphEdges:
    """Verify the compiled graph topology."""

    def test_graph_has_all_nodes(self, graph):
        node_names = graph.get_graph().nodes
        expected = {"router", "ask_missing", "retrieve", "tool_executor",
                     "generate", "evidence_gate", "respond", "__start__", "__end__"}
        assert expected.issubset(set(node_names))

    def test_invoke_returns_state(self, graph):
        state = _stub_state("hola ¿qué es una caución?")
        result = graph.invoke(state, config={"configurable": {"thread_id": "test1"}})
        assert "messages" in result

    def test_invoke_with_empty_message(self, graph):
        state = _stub_state("")
        result = graph.invoke(state, config={"configurable": {"thread_id": "test2"}})
        assert "messages" in result


class TestRouterConditionalEdges:
    """Edge routing decisions are correct for each intent category."""

    def test_educativa_routes_to_retrieve(self, graph):
        state = _stub_state("¿Qué es una caución?")
        result = graph.invoke(state, config={"configurable": {"thread_id": "educativa-test"}})
        assert result.get("intent") == "educativa"

    def test_missing_ticker_routes_to_ask_missing(self, graph):
        state = _stub_state("Analizá")
        result = graph.invoke(state, config={"configurable": {"thread_id": "missing-test"}})
        msgs = result.get("messages", [])
        # Should end with an AI message asking for ticker
        ai_msgs = [m for m in msgs if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1
        assert any("ticker" in m.content.lower() for m in ai_msgs)

    def test_retry_cap_enforced(self):
        """Evidence gate must terminate after MAX_RETRY_COUNT."""
        state = _stub_state(
            "¿Qué es una caución?",
            intent="educativa",
            draft_answer="Sin cita.",  # will fail evidence gate
            retry_count=2,
        )
        update = evidence_gate_node(state)
        # After 2 retries, should produce fallback final_answer
        assert "final_answer" in update
        assert "evidencia" in update["final_answer"].lower()


# ═══════════════════════════════════════════════════════════════════════════
# 5.3 — persistence
# ═══════════════════════════════════════════════════════════════════════════


class TestCheckpointPersistence:
    def test_save_and_load(self, temp_db):
        thread_id = "thread-save-1"
        save_checkpoint(thread_id, {"intent": "educativa", "retry_count": 1})
        loaded = load_checkpoint(thread_id)
        assert loaded is not None
        assert loaded["intent"] == "educativa"
        assert loaded["retry_count"] == 1

    def test_load_nonexistent(self, temp_db):
        assert load_checkpoint("nonexistent") is None

    def test_delete(self, temp_db):
        save_checkpoint("to-delete", {"intent": "cartera"})
        assert delete_checkpoint("to-delete") is True
        assert load_checkpoint("to-delete") is None

    def test_delete_nonexistent(self, temp_db):
        assert delete_checkpoint("never-saved") is False

    def test_update_overwrites(self, temp_db):
        save_checkpoint("overwrite", {"intent": "activo"})
        save_checkpoint("overwrite", {"intent": "alerta"})
        loaded = load_checkpoint("overwrite")
        assert loaded["intent"] == "alerta"

    def test_messages_key_stripped(self, temp_db):
        """Verify that non-serialisable message objects are NOT persisted."""
        from langchain_core.messages import HumanMessage
        save_checkpoint("strip-test", {"intent": "educativa", "messages": [HumanMessage(content="hola")]})
        loaded = load_checkpoint("strip-test")
        assert "messages" not in loaded
        assert loaded["intent"] == "educativa"


# ═══════════════════════════════════════════════════════════════════════════
# 5.4 — E2E flows for all intents
# ═══════════════════════════════════════════════════════════════════════════


class TestEducativaFlow:
    """RAG + evidence gate for educational questions."""

    @patch("retrieval.vector_store.search")
    @patch("retrieval.embedder.get_embedder")
    def test_complete_flow(self, mock_embedder, mock_search, graph):
        """Full educativa path: router → retrieve → generate → evidence_gate → respond."""
        from langchain_core.documents import Document

        mock_embedder.return_value = MagicMock()
        mock_search.return_value = [
            Document(
                page_content="Una caución es una operación de corto plazo.",
                metadata={"source": "caución.pdf", "page": 3},
            )
        ]

        state = _stub_state("¿Qué es una caución?")
        result = graph.invoke(state, config={"configurable": {"thread_id": "edu-e2e"}})

        assert result.get("intent") == "educativa"
        ai_msgs = [m for m in result.get("messages", []) if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1
        content = ai_msgs[-1].content
        assert any(
            keyword in content.lower()
            for keyword in ("caución", "plazo", "evidencia", "source")
        )


class TestActivoFlow:
    """Ticker analysis with MCP tools."""

    def test_routes_to_tool_executor(self, graph):
        state = _stub_state("Analizá META en diario")
        result = graph.invoke(state, config={"configurable": {"thread_id": "activo-e2e"}})
        assert result.get("intent") == "activo"


class TestAlertaFlow:
    """Alert creation with missing-data prompt."""

    def test_alerta_without_ticker_asks(self, graph):
        state = _stub_state("Crear una alerta")
        result = graph.invoke(state, config={"configurable": {"thread_id": "alerta-missing"}})
        ai_msgs = [m for m in result.get("messages", []) if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1
        assert "ticker" in ai_msgs[-1].content.lower()


class TestHipotesisFlow:
    """Thesis creation flow."""

    def test_routes_correctly(self, graph):
        state = _stub_state("Registrar hipótesis alcista para AAPL precio objetivo 200")
        result = graph.invoke(state, config={"configurable": {"thread_id": "hipotesis-e2e"}})
        assert result.get("intent") == "hipotesis"


class TestCarteraFlow:
    """Portfolio analysis flow."""

    def test_routes_correctly(self, graph):
        state = _stub_state("Analizá mi cartera")
        result = graph.invoke(state, config={"configurable": {"thread_id": "cartera-e2e"}})
        assert result.get("intent") == "cartera"


class TestComparacionFlow:
    """Instrument comparison flow."""

    def test_routes_to_retrieve(self, graph):
        state = _stub_state("Compará META vs AAPL")
        result = graph.invoke(state, config={"configurable": {"thread_id": "comp-e2e"}})
        assert result.get("intent") == "comparacion"


class TestContextoFlow:
    """User-provided context flow — no tool needed."""

    def test_passes_through(self, graph):
        state = _stub_state(
            "Teniendo en cuenta que tengo un perfil conservador, ¿qué me conviene?"
        )
        result = graph.invoke(state, config={"configurable": {"thread_id": "ctx-e2e"}})
        # Contexto intent may not match perfectly — depends on keywords
        ai_msgs = [m for m in result.get("messages", []) if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1


# ═══════════════════════════════════════════════════════════════════════════
# 5.4 — /chat API endpoint
# ═══════════════════════════════════════════════════════════════════════════


class TestChatEndpoint:
    """FastAPI ``POST /chat`` contract."""

    @pytest.fixture
    def client(self):
        from api.main import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def test_health_still_works(self, client):
        """Phase 7: /health returns 200 with status ok or degraded depending
        on whether ChromaDB is reachable in the test environment."""
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] in ("ok", "degraded")
        assert "checks" in resp.json()

    def test_chat_returns_answer(self, client, temp_db):
        resp = client.post("/chat", json={"message": "¿Qué es una caución?", "thread_id": "api-test-1"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert "answer" in body["data"]
        assert body["data"]["thread_id"] == "api-test-1"

    def test_chat_default_thread_id(self, client, temp_db):
        resp = client.post("/chat", json={"message": "Hola"})
        assert resp.status_code == 200
        assert resp.json()["data"]["thread_id"] == "default"

    def test_chat_empty_message_rejected(self, client, temp_db):
        resp = client.post("/chat", json={"message": "", "thread_id": "x"})
        assert resp.status_code == 422  # Pydantic validation

    def test_chat_missing_message_field(self, client, temp_db):
        resp = client.post("/chat", json={"thread_id": "x"})
        assert resp.status_code == 422

    def test_chat_multiple_threads_isolated(self, client, temp_db):
        """Two threads should produce independent invocations."""
        r1 = client.post("/chat", json={"message": "Hola", "thread_id": "t1"})
        r2 = client.post("/chat", json={"message": "Analizá META", "thread_id": "t2"})
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r1.json()["data"]["thread_id"] == "t1"
        assert r2.json()["data"]["thread_id"] == "t2"

    def test_chat_handle_error_message(self, client, temp_db):
        """Test that a valid message still returns ok even if intent is unknown."""
        resp = client.post("/chat", json={"message": "xyzzy123", "thread_id": "err-test"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True  # unknown intent is NOT a server error


# ═══════════════════════════════════════════════════════════════════════════
# Intent routing coverage: one parametrised test per intent keyword set
# ═══════════════════════════════════════════════════════════════════════════


class TestAllIntentsRouter:
    """Every intent is reachable from at least one keyword pattern."""

    @pytest.mark.parametrize("text,expected", [
        ("¿Qué es una caución?", "educativa"),
        ("Analizá mi cartera", "cartera"),
        ("Analizá META en diario", "activo"),
        ("Teniendo en cuenta mi situación, ¿qué hago?", "contexto"),
        ("Registrar tesis alcista para AAPL", "hipotesis"),
        ("Crear alerta para META", "alerta"),
        ("Compará META vs AAPL", "comparacion"),
    ])
    def test_each_intent_routed(self, text, expected):
        intent, _ = _rule_router(text)
        assert intent == expected, f"Expected {expected!r} for {text!r}, got {intent!r}"
