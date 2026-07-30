"""Tests for the /temas handler in the Chainlit UI.

``chainlit`` is only installed inside the UI container, so importing
``ui.app`` under pytest fails with ModuleNotFoundError — which is why this
module had no tests at all. A stub module registered in ``sys.modules``
before the import lifts that restriction without adding a dependency to
the local environment.

Scope is deliberately narrow: what the user is TOLD when the backend
answers. Chainlit rendering itself is not under test.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

# Must be registered before ui.app is imported. Only cl.Message is given
# real behaviour (see the messages fixture); everything else the module
# touches at import time — decorators, cl.Action — tolerates a MagicMock.
sys.modules.setdefault("chainlit", MagicMock())

import ui.app as app  # noqa: E402


async def _noop(_result=None):
    """Awaitable stand-in for the coroutines the handlers await."""
    return None


@pytest.fixture
def messages(monkeypatch) -> list[str]:
    """Capture the content of every cl.Message the handler sends."""
    sent: list[str] = []

    class _CapturingMessage:
        def __init__(self, content: str = "", **kwargs) -> None:
            self.content = content
            self.kwargs = kwargs
            sent.append(content)

        async def send(self):
            return self

        async def update(self):
            return self

    monkeypatch.setattr(app.cl, "Message", _CapturingMessage)
    return sent


@pytest.fixture
def backend(monkeypatch):
    """Return a factory that makes GET /library/topics answer with *payload*."""

    def _respond_with(payload: dict):
        class _Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc_info):
                return False

            async def get(self, url: str):
                return SimpleNamespace(json=lambda: payload)

        monkeypatch.setattr(app.httpx, "AsyncClient", lambda **kwargs: _Client())

    return _respond_with


class TestQuickActions:
    """Quick-action buttons must produce an answer, not homework.

    They used to print their query as an assistant message and leave the
    user to copy it into the input box, because Chainlit cannot prefill
    that box — so clicking a button accomplished nothing on its own.
    """

    @pytest.fixture
    def asked(self, monkeypatch):
        """Capture what was sent to the agent, and script the user's reply."""
        sent: list[str] = []
        monkeypatch.setattr(app, "_ask_agent", lambda text: _noop(sent.append(text)))
        return sent

    @staticmethod
    def _action(index: int):
        return SimpleNamespace(
            label=app._QUICK_ACTIONS[index]["label"], payload={"index": index}
        )

    def _script_user_reply(self, monkeypatch, reply):
        """Make cl.AskUserMessage(...).send() resolve to *reply*."""

        class _Ask:
            def __init__(self, *args, **kwargs):
                pass

            async def send(self):
                return reply

        monkeypatch.setattr(app.cl, "AskUserMessage", _Ask)

    async def test_complete_query_runs_without_asking(self, asked, monkeypatch) -> None:
        """"Revisar cartera" carries a full question — no prompt needed."""
        self._script_user_reply(monkeypatch, {"output": "no deberia usarse"})

        await app._handle_quick_action(self._action(1), 1)

        assert asked == ["Analizá mi cartera"]

    async def test_incomplete_query_asks_then_runs(self, asked, monkeypatch) -> None:
        """"Analizar activo" needs a ticker: ask, then send the real query."""
        self._script_user_reply(monkeypatch, {"output": "GGAL"})

        await app._handle_quick_action(self._action(0), 0)

        assert asked == ["Analizá GGAL en diario"]

    async def test_concept_button_sends_a_natural_question(
        self, asked, monkeypatch
    ) -> None:
        """A bare term must be turned into a question before searching.

        The string sent from here is the one embedded for retrieval.
        Measured against the real collection: "¿Qué es una caución?" ranks
        the caución document third, while both the bare term and a long
        prefix around it ("Explicame este tema del material: caución")
        fail to retrieve it at all.
        """
        self._script_user_reply(monkeypatch, {"output": "caución"})

        await app._handle_quick_action(self._action(2), 2)

        assert asked == ["¿Qué es una caución?"]

    async def test_user_written_question_is_left_alone(
        self, asked, monkeypatch
    ) -> None:
        """Someone who phrased a question knows better than the template."""
        self._script_user_reply(monkeypatch, {"output": "¿Cómo funciona una caución?"})

        await app._handle_quick_action(self._action(2), 2)

        assert asked == ["¿Cómo funciona una caución?"]

    async def test_slash_temas_as_the_reply_lists_topics(
        self, asked, monkeypatch, backend, messages
    ) -> None:
        """The concept prompt suggests /temas, so it must work when typed."""
        backend({"ok": True, "data": {"categories": []}})
        self._script_user_reply(monkeypatch, {"output": "/temas"})

        await app._handle_quick_action(self._action(2), 2)

        assert asked == []  # no se envía como pregunta al agente
        assert any("Todavía no hay documentos cargados" in m for m in messages)

    async def test_timeout_does_not_send_anything(
        self, asked, monkeypatch, messages
    ) -> None:
        """No reply means no query — and the user is told so."""
        self._script_user_reply(monkeypatch, None)

        await app._handle_quick_action(self._action(0), 0)

        assert asked == []
        assert any("Sin respuesta" in m for m in messages)

    async def test_empty_reply_sends_nothing(self, asked, monkeypatch) -> None:
        self._script_user_reply(monkeypatch, {"output": "   "})

        await app._handle_quick_action(self._action(0), 0)

        assert asked == []


class TestSourceFormatting:
    """Citations are reformatted for reading, not left as raw markers.

    The model emits ``[source: path/file.pdf, page N]`` once per page, so a
    document quoted on three pages printed its full path three times under
    the answer. Grouping happens here rather than in the prompt because the
    model cannot be relied on to present consistently.
    """

    def test_groups_pages_of_the_same_document(self) -> None:
        answer = (
            "La TIR es el rendimiento exigido.\n\n"
            "Fuentes: [source: 03-bonos-hard-dollar/03-06 - Precio del Bono_ TIR Aplicada.pdf, page 3], "
            "[source: 03-bonos-hard-dollar/03-06 - Precio del Bono_ TIR Aplicada.pdf, page 13], "
            "[source: 03-bonos-hard-dollar/03-07 - Glosario Renta Fija.pdf, page 1]"
        )

        body, sources = app._split_sources(answer)

        assert body == "La TIR es el rendimiento exigido."
        assert "03-06 · Precio del Bono: TIR Aplicada" in sources
        assert "págs. 3, 13" in sources
        assert "03-07 · Glosario Renta Fija" in sources
        assert "pág. 1" in sources
        # El path completo y el marcador crudo no deben sobrevivir
        assert "03-bonos-hard-dollar/" not in sources
        assert "[source:" not in sources and ".pdf" not in sources

    def test_answer_without_citations_is_untouched(self) -> None:
        answer = "No encontré evidencia en el material cargado para responder eso."

        body, sources = app._split_sources(answer)

        assert body == answer
        assert sources == ""

    def test_inline_citations_are_removed_from_the_body(self) -> None:
        """Some answers cite mid-sentence instead of in a Fuentes block."""
        answer = "El cupón se paga semestral [source: guia.pdf, page 2] según el prospecto."

        body, sources = app._split_sources(answer)

        assert "[source:" not in body
        assert "guia" in sources

    def test_pages_are_sorted_and_deduplicated(self) -> None:
        answer = (
            "Texto. [source: a.pdf, page 9] [source: a.pdf, page 2] [source: a.pdf, page 9]"
        )

        _, sources = app._split_sources(answer)

        assert "págs. 2, 9" in sources


class TestTopicsCommandErrorReporting:
    """A broken backend and an empty library must not look the same.

    They used to: the handler read ``categories`` only when ``ok`` was
    true and defaulted to an empty list otherwise, so a backend failure
    rendered the "nothing ingested yet" message. That told users to run an
    ingestion script to fix a problem ingestion cannot fix — and anyone who
    had already ingested was told their documents were not there.
    """

    async def test_backend_error_is_surfaced(self, messages, backend) -> None:
        backend(
            {
                "ok": False,
                "data": {"categories": []},
                "error": "Could not connect to a Chroma server",
            }
        )

        await app._handle_topics_command()

        assert len(messages) == 1
        assert "Could not connect to a Chroma server" in messages[0]

    async def test_backend_error_does_not_claim_the_library_is_empty(
        self, messages, backend
    ) -> None:
        """The misleading advice must be gone, not merely accompanied."""
        backend({"ok": False, "data": {"categories": []}, "error": "boom"})

        await app._handle_topics_command()

        assert "scripts/ingest_pdfs.py" not in messages[0]
        assert "Todavía no hay documentos cargados" not in messages[0]

    async def test_error_field_missing_still_reports_a_failure(
        self, messages, backend
    ) -> None:
        """``ok: false`` with no error text must still read as a failure."""
        backend({"ok": False, "data": {"categories": []}})

        await app._handle_topics_command()

        assert "Error desconocido" in messages[0]

    async def test_empty_library_keeps_the_ingestion_hint(
        self, messages, backend
    ) -> None:
        """A successful but empty response is the case that advice fits."""
        backend({"ok": True, "data": {"categories": []}})

        await app._handle_topics_command()

        assert len(messages) == 1
        assert "Todavía no hay documentos cargados" in messages[0]

    async def test_topics_are_listed_when_present(self, messages, backend) -> None:
        """The happy path still renders a header plus one message per category."""
        backend(
            {
                "ok": True,
                "data": {
                    "categories": [
                        {"category": "Renta Fija", "topics": ["Bonos", "Lecaps"]},
                        {"category": "Renta Variable", "topics": ["Acciones"]},
                    ]
                },
            }
        )

        await app._handle_topics_command()

        assert "3" in messages[0]  # 3 topics total
        assert "2" in messages[0]  # across 2 categories
        assert any("Renta Fija" in m for m in messages[1:])
        assert any("Renta Variable" in m for m in messages[1:])

    async def test_unreachable_api_is_reported(self, messages, monkeypatch) -> None:
        """A transport-level failure keeps its own distinct message."""

        class _Exploding:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc_info):
                return False

            async def get(self, url: str):
                raise ConnectionError("api down")

        monkeypatch.setattr(app.httpx, "AsyncClient", lambda **kwargs: _Exploding())

        await app._handle_topics_command()

        assert "api down" in messages[0]


class TestAsQuestion:
    """Wording decides retrieval, so the transformation is pinned here."""

    @pytest.mark.parametrize("raw,expected", [
        ("caución", "¿Qué es una caución?"),
        ("TIR", "¿Qué es una TIR?"),
        ("la caución bursátil", "¿Qué es la caución bursátil?"),
        ("un CEDEAR", "¿Qué es un CEDEAR?"),
    ])
    def test_bare_terms_become_questions(self, raw, expected) -> None:
        assert app._as_question(raw) == expected

    @pytest.mark.parametrize("raw", [
        "¿Cómo funciona una caución?",
        "qué es un CEDEAR",
        "cauciones?",
        "¿Cuál es la diferencia entre TIR y TNA?",
    ])
    def test_existing_questions_pass_through(self, raw) -> None:
        assert app._as_question(raw) == raw.strip()
