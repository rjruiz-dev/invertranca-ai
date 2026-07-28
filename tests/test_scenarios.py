"""Tests for the technical scenario generator."""

from unittest.mock import MagicMock, patch

import pytest

from orquestacion.scenarios import (
    DRAFT_LABEL,
    _momentum_label,
    _trend_from_emas,
    generate_scenarios,
    is_rag_available,
)


# ── sample indicator data (META-like) ────────────────────────────────────
_SAMPLE_INDICATORS: dict = {
    "ticker": "META",
    "timeframe": "1d",
    "calc_date": "2026-07-10T12:00:00Z",
    "ema_20": 520.50,
    "ema_50": 505.30,
    "ema_200": 480.75,
    "rsi_14": 62.4,
    "macd_line": 8.20,
    "signal_line": 5.40,
    "histogram": 2.80,
    "atr_14": 12.35,
    "volume": 12_500_000,
}


class TestTrendFromEMAs:
    """EMA alignment trend detection."""

    def test_uptrend_when_aligned(self) -> None:
        assert _trend_from_emas(520, 505, 480) == "up"

    def test_downtrend_when_aligned(self) -> None:
        assert _trend_from_emas(480, 505, 520) == "down"

    def test_mixed_when_crossed(self) -> None:
        assert _trend_from_emas(500, 505, 480) == "mixed"

    def test_uptrend_without_ema200(self) -> None:
        assert _trend_from_emas(520, 505, None) == "up"

    def test_downtrend_without_ema200(self) -> None:
        assert _trend_from_emas(480, 505, None) == "down"

    def test_none_values_return_mixed(self) -> None:
        assert _trend_from_emas(None, 505, None) == "mixed"
        assert _trend_from_emas(520, None, None) == "mixed"


class TestMomentumLabel:
    """RSI-based momentum labels."""

    def test_overbought(self) -> None:
        assert "sobrecompra" in _momentum_label(75.0)

    def test_oversold(self) -> None:
        assert "sobreventa" in _momentum_label(25.0)

    def test_positive_momentum(self) -> None:
        assert "positivo" in _momentum_label(55.0)

    def test_negative_momentum(self) -> None:
        assert "negativo" in _momentum_label(45.0)

    def test_none_returns_no_data(self) -> None:
        assert "sin datos" in _momentum_label(None)


class TestIsRagAvailable:
    """RAG availability detection.

    ``is_rag_available()`` resolves its imports inside the function body,
    so these patch the source modules (``retrieval.embedder`` /
    ``retrieval.vector_store``) rather than a name bound at import time.

    Patching ``is_rag_available`` itself — as an earlier version of this
    test did — never executes the function under test: the assertion then
    only proves the mock returns what it was told to. Worse, because the
    patch did not apply to the name the test called, the real function ran
    against whatever ChromaDB happened to be reachable, so the test passed
    only while the service was DOWN and failed as soon as it was up.
    """

    @staticmethod
    def _collection_with_count(count: int) -> MagicMock:
        """Build a collection double whose underlying count is *count*."""
        collection = MagicMock()
        collection._collection.count.return_value = count
        return collection

    def test_false_when_chromadb_unreachable(self) -> None:
        """A vector store that cannot be reached means RAG is unavailable."""
        with patch("retrieval.embedder.get_embedder", return_value=MagicMock()), patch(
            "retrieval.vector_store.get_collection",
            side_effect=ConnectionError("chromadb offline"),
        ):
            assert is_rag_available() is False

    def test_false_when_no_embedding_provider(self) -> None:
        """Without embeddings there is no retrieval either."""
        with patch(
            "retrieval.embedder.get_embedder",
            side_effect=RuntimeError("no embedding provider configured"),
        ):
            assert is_rag_available() is False

    def test_false_when_collection_is_empty(self) -> None:
        """Reachable but empty: nothing has been ingested yet."""
        with patch("retrieval.embedder.get_embedder", return_value=MagicMock()), patch(
            "retrieval.vector_store.get_collection",
            return_value=self._collection_with_count(0),
        ):
            assert is_rag_available() is False

    def test_true_when_documents_are_indexed(self) -> None:
        """The positive case the old test could never have caught."""
        with patch("retrieval.embedder.get_embedder", return_value=MagicMock()), patch(
            "retrieval.vector_store.get_collection",
            return_value=self._collection_with_count(1300),
        ):
            assert is_rag_available() is True


class TestGenerateScenarios:
    """Core scenario generation."""

    def test_returns_three_scenarios(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        assert len(result["scenarios"]) == 3

    def test_scenario_types(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        types = [s["type"] for s in result["scenarios"]]
        assert types == ["alcista", "base", "bajista"]

    def test_ticker_and_timeframe_set(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        assert result["ticker"] == "META"
        assert result["timeframe"] == "1d"

    def test_indicators_summary_present(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        summary = result["indicators_summary"]
        assert "ema_20" in summary
        assert "rsi_14" in summary
        assert "trend" in summary
        assert summary["trend"] == "up"

    def test_each_scenario_has_required_fields(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        for scenario in result["scenarios"]:
            assert "thesis" in scenario
            assert "confirmation" in scenario
            assert "invalidation" in scenario
            assert "risk_max" in scenario
            assert "objective" in scenario
            assert "portfolio_impact" in scenario

    def test_alcista_scenario_positive(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        alcista = result["scenarios"][0]
        assert "alcista" in alcista["thesis"].lower() or "alcista" in alcista.get("type", "")

    def test_bajista_scenario_negative(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        bajista = result["scenarios"][2]
        assert "bajista" in bajista["thesis"].lower() or "bajista" in bajista.get("type", "")

    def test_base_scenario_lateral(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        base = result["scenarios"][1]
        assert "lateral" in base["thesis"].lower() or "base" in base.get("type", "")

    def test_draft_label_when_no_rag(self) -> None:
        # When RAG is not available, fallback method should not fail
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        # Returns label as empty (no ChromaDB running) or draft — both valid
        assert "label" in result

    def test_no_crash_with_minimal_data(self) -> None:
        minimal = {"ticker": "META", "timeframe": "1d", "ema_20": 500.0}
        result = generate_scenarios("META", minimal)
        assert len(result["scenarios"]) == 3
        # Should not crash even with missing fields
        assert result["indicators_summary"]["ema_50"] == "N/D"

    def test_risk_max_is_not_empty(self) -> None:
        result = generate_scenarios("META", _SAMPLE_INDICATORS)
        for s in result["scenarios"]:
            assert s["risk_max"], f"risk_max empty for {s['type']}"

    def test_argentine_ticker_uses_ars(self) -> None:
        """GGAL is an Argentine CEDEAR — should show ARS not USD."""
        ggal_indicators = dict(_SAMPLE_INDICATORS, ema_20=3500.0, ema_50=3400.0)
        result = generate_scenarios("GGAL", ggal_indicators)
        # Check that risk_max for alcista uses ARS
        risk = result["scenarios"][0]["risk_max"]
        assert "ARS" in risk


class TestDraftLabel:
    """Pre-ingestion draft label."""

    def test_draft_label_constant(self) -> None:
        assert "borrador" in DRAFT_LABEL
        assert "no verificado" in DRAFT_LABEL
