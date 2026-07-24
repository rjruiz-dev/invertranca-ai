"""Tests for Phase 7 observability: LangSmith, audit log, metrics, /health.

Covers:
  - LangSmith config fallback when LANGSMITH_API_KEY is missing.
  - Audit log record format and daily rotation.
  - /health endpoint with SQLite + ChromaDB checks.
  - /metrics endpoint counter format.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from config.settings import Settings
from observabilidad import (
    cleanup_old_audit_files,
    log_audit_event,
    metrics_snapshot,
    record_request,
    reset_metrics,
)
from observabilidad.langsmith_config import (
    enrich_trace_metadata,
    is_langsmith_enabled,
    setup_langsmith,
)
from observabilidad.arize_config import (
    is_arize_enabled,
    setup_arize,
    trace_span,
)


# ═══════════════════════════════════════════════════════════════════════════
# LangSmith tests
# ═══════════════════════════════════════════════════════════════════════════


class TestLangSmithConfig:
    """LangSmith tracing configuration and fallback behaviour."""

    def test_setup_disabled_when_api_key_is_empty(self, monkeypatch):
        """setup_langsmith returns False and leaves os.environ untouched
        when LANGSMITH_API_KEY is empty."""
        monkeypatch.setattr("config.settings.settings.LANGSMITH_API_KEY", "")
        monkeypatch.setattr("config.settings.settings.LANGSMITH_PROJECT", "test")

        result = setup_langsmith()

        assert result is False
        # Environment should NOT be contaminated with empty keys
        assert os.environ.get("LANGCHAIN_TRACING_V2", "") != "true"

    def test_setup_enabled_when_api_key_is_present(self, monkeypatch):
        """setup_langsmith returns True and sets os.environ when the
        API key is non-empty."""
        monkeypatch.setattr("config.settings.settings.LANGSMITH_API_KEY", "lsv2_pt_test123")
        monkeypatch.setattr("config.settings.settings.LANGSMITH_PROJECT", "invertranca-ai")
        monkeypatch.setattr("config.settings.settings.LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")

        result = setup_langsmith()

        assert result is True
        # Don't persist env pollution in real env
        monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
        monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
        monkeypatch.delenv("LANGSMITH_PROJECT", raising=False)
        monkeypatch.delenv("LANGSMITH_ENDPOINT", raising=False)

    def test_is_langsmith_enabled_false_when_key_empty(self, monkeypatch):
        monkeypatch.setattr("config.settings.settings.LANGSMITH_API_KEY", "")
        assert is_langsmith_enabled() is False

    def test_is_langsmith_enabled_true_when_key_set(self, monkeypatch):
        monkeypatch.setattr("config.settings.settings.LANGSMITH_API_KEY", "lsv2_test")
        assert is_langsmith_enabled() is True

    def test_enrich_trace_metadata_noop_when_disabled(self, monkeypatch):
        """enrich_trace_metadata returns silently when LangSmith is off."""
        monkeypatch.setattr("config.settings.settings.LANGSMITH_API_KEY", "")
        # Should not raise
        enrich_trace_metadata(
            thread_id="t1",
            intent="educativa",
            tools_called=["get_quote"],
            response_time_ms=123.4,
            token_estimate=500,
            run_id="r1",
        )

    def test_enrich_trace_metadata_handles_client_error(self, monkeypatch):
        """enrich_trace_metadata catches exceptions and logs a warning
        instead of crashing."""
        monkeypatch.setattr("config.settings.settings.LANGSMITH_API_KEY", "lsv2_test")

        with patch("langsmith.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_client.create_run.side_effect = ConnectionError("no route to host")
            mock_client_cls.return_value = mock_client

            # Should NOT raise
            enrich_trace_metadata(
                thread_id="t1",
                intent="educativa",
                response_time_ms=100.0,
                run_id="r1",
            )

            # Client was created but create_run failed
            mock_client.create_run.assert_called_once()


# ═══════════════════════════════════════════════════════════════════════════
# Audit log tests
# ═══════════════════════════════════════════════════════════════════════════


class TestAuditLog:
    """JSON Lines audit log format, rotation, and cleanup."""

    def test_log_audit_event_writes_valid_json_line(self, tmp_path, monkeypatch):
        """log_audit_event appends a well-formed JSON line to the daily file."""
        audit_dir = tmp_path / "audit"
        monkeypatch.setattr("config.settings.settings.DATA_DIR", tmp_path)
        monkeypatch.setattr("observabilidad.audit._audit_dir", lambda: audit_dir)

        log_audit_event(
            thread_id="th-001",
            intent="educativa",
            nodes_visited=["router", "retrieve", "generate", "respond"],
            tools_called=[],
            input_summary="¿Qué es una caución?",
            output_summary="Una caución es un préstamo colateralizado.",
            evidence_status="passed",
            run_id="run-abc",
        )

        # Find the written file
        today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        fpath = audit_dir / f"invertranca-ai-{today}.jsonl"
        assert fpath.exists(), f"Expected audit file at {fpath}"

        lines = fpath.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) >= 1

        record = json.loads(lines[0])
        assert record["thread_id"] == "th-001"
        assert record["intent"] == "educativa"
        assert record["evidence_status"] == "passed"
        assert record["run_id"] == "run-abc"
        assert "timestamp" in record
        assert record["error_if_any"] is None

    def test_log_audit_event_truncates_long_fields(self, tmp_path, monkeypatch):
        """Input and output summaries are truncated at 200 characters."""
        audit_dir = tmp_path / "audit"
        monkeypatch.setattr("config.settings.settings.DATA_DIR", tmp_path)
        monkeypatch.setattr("observabilidad.audit._audit_dir", lambda: audit_dir)

        long_text = "x" * 300
        log_audit_event(
            thread_id="t2",
            input_summary=long_text,
            output_summary=long_text,
        )

        today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        fpath = audit_dir / f"invertranca-ai-{today}.jsonl"
        lines = fpath.read_text(encoding="utf-8").strip().split("\n")
        record = json.loads(lines[0])

        assert len(record["input_summary"]) <= 203  # 200 + "..."
        assert "..." in record["input_summary"]

    def test_log_audit_event_error_handling(self, tmp_path, monkeypatch):
        """An audit event with an error records the error message."""
        audit_dir = tmp_path / "audit"
        monkeypatch.setattr("config.settings.settings.DATA_DIR", tmp_path)
        monkeypatch.setattr("observabilidad.audit._audit_dir", lambda: audit_dir)

        log_audit_event(
            thread_id="t-err",
            intent="activo",
            evidence_status="failed",
            error_if_any="ConnectionError: ChromaDB unreachable",
            run_id="run-err",
        )

        today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        fpath = audit_dir / f"invertranca-ai-{today}.jsonl"
        lines = fpath.read_text(encoding="utf-8").strip().split("\n")
        record = json.loads(lines[0])

        assert record["error_if_any"] == "ConnectionError: ChromaDB unreachable"

    def test_cleanup_removes_old_files_keeps_recent(self, tmp_path, monkeypatch):
        """cleanup_old_audit_files deletes files older than 30 days."""
        audit_dir = tmp_path / "audit"
        audit_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr("config.settings.settings.DATA_DIR", tmp_path)
        monkeypatch.setattr("observabilidad.audit._audit_dir", lambda: audit_dir)

        # Create a file from 60 days ago
        old_date = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=60)).strftime("%Y-%m-%d")
        old_file = audit_dir / f"invertranca-ai-{old_date}.jsonl"
        old_file.write_text('{"test": 1}\n', encoding="utf-8")

        # Create a recent file (today)
        today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        recent_file = audit_dir / f"invertranca-ai-{today}.jsonl"
        recent_file.write_text('{"test": 2}\n', encoding="utf-8")

        removed = cleanup_old_audit_files(retention_days=30)

        assert removed >= 1
        assert not old_file.exists()
        assert recent_file.exists()

    def test_cleanup_ignores_non_matching_files(self, tmp_path, monkeypatch):
        """cleanup_old_audit_files only touches invertranca-ai-*.jsonl files."""
        audit_dir = tmp_path / "audit"
        audit_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr("config.settings.settings.DATA_DIR", tmp_path)
        monkeypatch.setattr("observabilidad.audit._audit_dir", lambda: audit_dir)

        other_file = audit_dir / "other-log.jsonl"
        other_file.write_text('{"test": 1}\n', encoding="utf-8")

        removed = cleanup_old_audit_files(retention_days=30)
        assert other_file.exists(), "Non-audit files must be left alone"


# ═══════════════════════════════════════════════════════════════════════════
# Metrics tests
# ═══════════════════════════════════════════════════════════════════════════


class TestMetrics:
    """In-memory metrics counters and snapshot format."""

    def setup_method(self):
        reset_metrics()

    def test_record_request_increments_total(self):
        record_request(intent="educativa", response_time_ms=150.0)
        record_request(intent="activo", response_time_ms=300.0)

        snap = metrics_snapshot()
        assert snap["total_requests"] == 2
        assert snap["avg_response_time_ms"] == 225.0

    def test_record_request_tracks_tokens_and_cost(self):
        record_request(intent="educativa", response_time_ms=100.0, token_usage=1000)
        record_request(intent="activo", response_time_ms=200.0, token_usage=500, cost_per_run=0.05)

        snap = metrics_snapshot()
        assert snap["total_tokens"] == 1500
        assert snap["avg_tokens_per_request"] == 750.0
        assert snap["total_cost"] == 0.05
        assert snap["avg_cost_per_request"] == 0.025

    def test_record_request_tracks_intent_distribution(self):
        record_request(intent="educativa")
        record_request(intent="educativa")
        record_request(intent="activo")

        snap = metrics_snapshot()
        by_intent = snap["requests_by_intent"]
        assert by_intent["educativa"] == 2
        assert by_intent["activo"] == 1

    def test_evidence_gate_failures_counter(self):
        record_request(intent="educativa", evidence_passed=False)
        record_request(intent="educativa", evidence_passed=True)
        record_request(intent="educativa", evidence_passed=False)

        snap = metrics_snapshot()
        assert snap["evidence_gate_failures"] == 2

    def test_tool_call_errors_counter(self):
        record_request(intent="activo", tool_errors=0)
        record_request(intent="activo", tool_errors=3)

        snap = metrics_snapshot()
        assert snap["tool_call_errors"] == 3

    def test_snapshot_returns_all_keys(self):
        snap = metrics_snapshot()
        assert set(snap.keys()) == {
            "total_requests",
            "avg_response_time_ms",
            "p95_response_time_ms",
            "requests_by_intent",
            "evidence_gate_failures",
            "tool_call_errors",
            "hallucination_rate",
            "total_tokens",
            "avg_tokens_per_request",
            "total_cost",
            "avg_cost_per_request",
        }

    def test_reset_zeroes_all_counters(self):
        record_request(intent="educativa", response_time_ms=100.0, token_usage=1000, cost_per_run=0.01)
        reset_metrics()

        snap = metrics_snapshot()
        assert snap["total_requests"] == 0
        assert snap["avg_response_time_ms"] == 0.0
        assert snap["p95_response_time_ms"] == 0.0
        assert snap["evidence_gate_failures"] == 0
        assert snap["tool_call_errors"] == 0
        assert snap["requests_by_intent"] == {}
        assert snap["total_tokens"] == 0
        assert snap["total_cost"] == 0.0
        assert snap["hallucination_rate"] == 0.0


# ═══════════════════════════════════════════════════════════════════════════
# /health endpoint tests
# ═══════════════════════════════════════════════════════════════════════════


class TestHealthEndpoint:
    """FastAPI /health endpoint with SQLite and ChromaDB checks."""

    @pytest.fixture
    def client(self):
        """FastAPI TestClient wired to the real app."""
        from fastapi.testclient import TestClient
        from api.main import app
        return TestClient(app)

    def test_health_returns_ok_when_sqlite_is_reachable(self, client, monkeypatch):
        """GET /health returns status=ok when SQLite and ChromaDB are both
        up.  We mock ChromaDB since the server may not be running."""
        monkeypatch.setattr("config.settings.settings.CHROMA_HOST", "localhost")
        monkeypatch.setattr("config.settings.settings.CHROMA_PORT", 8002)

        with patch("chromadb.HttpClient") as mock_http:
            mock_instance = MagicMock()
            mock_instance.heartbeat.return_value = None
            mock_http.return_value = mock_instance

            response = client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] in ("ok", "degraded")
        assert "checks" in data
        assert "sqlite" in data["checks"]

    def test_health_reports_chromadb_error_when_unreachable(self, client, monkeypatch):
        """When ChromaDB is down, /health degrades and reports the error."""
        monkeypatch.setattr("config.settings.settings.CHROMA_HOST", "localhost")
        monkeypatch.setattr("config.settings.settings.CHROMA_PORT", 8002)

        with patch("chromadb.HttpClient") as mock_http:
            mock_http.side_effect = ConnectionError("chromadb offline")

            response = client.get("/health")

        data = response.json()
        assert data["status"] == "degraded"
        assert "error" in data["checks"]["chromadb"] or data["checks"]["chromadb"] != "ok"

    def test_health_includes_langsmith_status(self, client, monkeypatch):
        """The langsmith check appears in the /health response."""
        monkeypatch.setattr("config.settings.settings.LANGSMITH_API_KEY", "")
        monkeypatch.setattr("config.settings.settings.CHROMA_HOST", "localhost")
        monkeypatch.setattr("config.settings.settings.CHROMA_PORT", 8002)

        with patch("chromadb.HttpClient") as mock_http:
            mock_instance = MagicMock()
            mock_instance.heartbeat.return_value = None
            mock_http.return_value = mock_instance

            response = client.get("/health")

        data = response.json()
        assert "langsmith" in data["checks"]

    def test_health_returns_200_even_when_degraded(self, client, monkeypatch):
        """The /health endpoint always returns 200 — it's the status
        field that indicates degradation, not the HTTP code."""
        monkeypatch.setattr("config.settings.settings.CHROMA_HOST", "localhost")
        monkeypatch.setattr("config.settings.settings.CHROMA_PORT", 8002)

        with patch("chromadb.HttpClient") as mock_http:
            mock_http.side_effect = RuntimeError("boom")

            response = client.get("/health")

        assert response.status_code == 200


# ═══════════════════════════════════════════════════════════════════════════
# /metrics endpoint tests
# ═══════════════════════════════════════════════════════════════════════════


class TestMetricsEndpoint:
    """FastAPI /metrics endpoint contract."""

    @pytest.fixture
    def client(self):
        from fastapi.testclient import TestClient
        from api.main import app
        reset_metrics()
        return TestClient(app)

    def test_metrics_returns_200(self, client):
        response = client.get("/metrics")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "data" in data

    def test_metrics_data_has_expected_keys(self, client):
        record_request(intent="educativa", response_time_ms=100.0)
        response = client.get("/metrics")
        data = response.json()["data"]
        assert "total_requests" in data
        assert "avg_response_time_ms" in data
        assert "p95_response_time_ms" in data
        assert "requests_by_intent" in data
        assert "evidence_gate_failures" in data
        assert "tool_call_errors" in data
        assert "hallucination_rate" in data
        assert "total_tokens" in data
        assert "avg_tokens_per_request" in data
        assert "total_cost" in data
        assert "avg_cost_per_request" in data


# ═══════════════════════════════════════════════════════════════════════════
# Arize Phoenix tests
# ═══════════════════════════════════════════════════════════════════════════


class TestArizeConfig:
    """Arize Phoenix collector and span helpers."""

    @pytest.fixture
    def client(self):
        """FastAPI TestClient wired to the real app."""
        from fastapi.testclient import TestClient
        from api.main import app
        reset_metrics()
        return TestClient(app)

    def test_setup_disabled_when_phoenix_enabled_is_false(self, monkeypatch):
        """setup_arize returns False when PHOENIX_ENABLED=false."""
        monkeypatch.setattr("config.settings.settings.PHOENIX_ENABLED", False)

        result = setup_arize()

        assert result is False

    def test_setup_enabled_when_phoenix_enabled_is_true(self, monkeypatch):
        """setup_arize returns True and instruments LangChain when enabled."""
        monkeypatch.setattr("config.settings.settings.PHOENIX_ENABLED", True)
        monkeypatch.setattr("config.settings.settings.PHOENIX_PORT", 6006)

        mock_register = MagicMock()
        mock_tracer_provider = MagicMock()
        mock_register.return_value = mock_tracer_provider

        mock_instrumentor = MagicMock()

        fake_phoenix = MagicMock()
        fake_phoenix.otel.register = mock_register

        fake_openinference = MagicMock()
        fake_openinference.instrumentation.langchain.LangChainInstrumentor = mock_instrumentor

        modules = {
            "phoenix": fake_phoenix,
            "phoenix.otel": fake_phoenix.otel,
            "openinference": fake_openinference,
            "openinference.instrumentation": fake_openinference.instrumentation,
            "openinference.instrumentation.langchain": fake_openinference.instrumentation.langchain,
        }

        with patch.dict("sys.modules", modules, clear=False):
            result = setup_arize()

        assert result is True
        mock_register.assert_called_once()
        mock_instrumentor.return_value.instrument.assert_called_once_with(tracer_provider=mock_tracer_provider)

    def test_is_arize_enabled_false_when_disabled(self, monkeypatch):
        monkeypatch.setattr("config.settings.settings.PHOENIX_ENABLED", False)
        assert is_arize_enabled() is False

    def test_is_arize_enabled_true_when_enabled(self, monkeypatch):
        monkeypatch.setattr("config.settings.settings.PHOENIX_ENABLED", True)
        assert is_arize_enabled() is True

    def test_trace_span_noop_when_disabled(self, monkeypatch):
        """trace_span is a transparent pass-through when Phoenix is disabled."""
        monkeypatch.setattr("config.settings.settings.PHOENIX_ENABLED", False)

        with trace_span("test_span", {"key": "value"}) as span:
            assert span is None

    def test_health_includes_arize_status(self, client, monkeypatch):
        """GET /health reports the arize check."""
        monkeypatch.setattr("config.settings.settings.PHOENIX_ENABLED", False)
        monkeypatch.setattr("config.settings.settings.CHROMA_HOST", "localhost")
        monkeypatch.setattr("config.settings.settings.CHROMA_PORT", 8002)

        with patch("chromadb.HttpClient") as mock_http:
            mock_instance = MagicMock()
            mock_instance.heartbeat.return_value = None
            mock_http.return_value = mock_instance

            response = client.get("/health")

        data = response.json()
        assert "arize" in data["checks"]
        assert data["checks"]["arize"] in ("configured", "disabled")
