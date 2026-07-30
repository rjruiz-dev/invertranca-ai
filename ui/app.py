"""Chainlit entry point for InverTranca AI.

Phase 6 — chat-first UI with:
- Welcome screen and quick-action buttons
- Streaming responses from the FastAPI /chat backend
- Sidebar tabs: Cartera, Alertas, Hipótesis, Fuentes
- File upload for Bullmarket Excel
- Text input for user context (news, transcripts)

Backend: connects to the FastAPI agent via HTTP POST /chat.
Run with: chainlit run ui/app.py --port 8501
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any

import chainlit as cl
import httpx

from config.settings import settings

logger = logging.getLogger(__name__)

API_BASE = f"http://{settings.API_HOST}:{settings.API_PORT}"

# ── quick-action definitions ──────────────────────────────────────────────

# Cada botón o bien lleva una consulta completa (``message``, se envía tal
# cual) o bien le falta un dato, y entonces lo pide con ``prompt`` y arma la
# consulta con ``template``.
#
# Antes todos mostraban su texto como mensaje del asistente para que el
# usuario lo copiara: Chainlit no permite escribir en el cuadro de entrada,
# así que el botón no hacía nada útil y quedaba en manos de la persona
# copiar y pegar. Preguntar el dato que falta y disparar la consulta es lo
# que un atajo debería hacer.
_QUICK_ACTIONS: list[dict[str, Any]] = [
    {
        "label": "🔍 Analizar activo",
        "description": "Análisis técnico de un CEDEAR",
        "prompt": "¿Qué activo querés analizar? Escribí su ticker (por ejemplo: META, AAPL, GGAL).",
        "template": "Analizá {} en diario",
    },
    {
        "label": "📊 Revisar cartera",
        "description": "Concentración y distribución",
        "message": "Analizá mi cartera",
    },
    {
        "label": "📚 Aprender concepto",
        "description": "Consultá tus PDFs cargados",
        "prompt": (
            "¿Qué concepto querés que te explique? Por ejemplo: caución, TIR, CEDEAR.\n\n"
            "Si no sabés por dónde empezar, escribí `/temas` para ver tus documentos."
        ),
        # La consulta se arma con _as_question(), no con un template fijo:
        # el texto que se manda ES el que se embebe para buscar, y un
        # prefijo largo sobre una palabra corta ahoga su señal. Medido:
        # "¿Qué es una caución?" trae el PDF de cauciones tercero, mientras
        # que "Explicame este tema del material: caución" no lo trae.
        "as_question": True,
    },
    {
        "label": "📎 Cargar contexto",
        "description": "Agregá noticias o datos propios",
        "prompt": "Pegá la noticia, el dato o el texto que quieras que tenga en cuenta.",
        "template": "Contexto: {}",
    },
]

# ── /temas command definition ──────────────────────────────────────────────

_TOPICS_COMMAND_ID = "Temas"
_TOPICS_COMMAND = {
    "id": _TOPICS_COMMAND_ID,
    "icon": "book-open",
    "description": "Ver temas disponibles para preguntar",
}


# ── sidebar elements ──────────────────────────────────────────────────────


async def _build_sidebar() -> None:
    """Populate the Chainlit sidebar with tabs and elements."""
    # Portfolio upload
    await cl.ChatSettings(
        [
            cl.input_widget.TextInput(
                id="context_text",
                label="Contexto adicional",
                placeholder="Pegá noticias, transcripciones o notas...",
                initial="",
            ),
        ]
    ).send()

    # ── Cartera tab ─────────────────────────────────────────────────────
    health = await _probe_api_health()

    if health.get("status") == "ok":
        footer = "🟢 API conectada"
    elif health.get("status") == "degraded":
        # La API responde pero alguna dependencia no: decirlo, en vez de
        # dar por caída una API que está atendiendo consultas.
        failing = [k for k, v in (health.get("checks") or {}).items() if v not in ("ok", "configured")]
        detalle = f" ({', '.join(failing)})" if failing else ""
        footer = f"🟡 API conectada — con servicios degradados{detalle}"
    else:
        footer = "🔴 API no disponible"

    elements = [
        cl.Text(
            name="Estado",
            content=f"{footer}\n\n**InverTranca AI** — asistente educativo para inversores argentinos.",
            display="inline",
        ),
    ]
    await cl.Message(content="", elements=elements).send()


# ── on_chat_start ─────────────────────────────────────────────────────────


@cl.on_chat_start
async def start() -> None:
    """Build welcome screen with quick actions and sidebar."""
    await cl.context.emitter.set_commands([_TOPICS_COMMAND])
    await _build_sidebar()

    # Quick action buttons
    actions = [
        cl.Action(
            name=f"quick_{i}",
            payload={"index": i},
            label=qa["label"],
            description=qa["description"],
        )
        for i, qa in enumerate(_QUICK_ACTIONS)
    ]

    # El orden importa: la flecha que anuncia los botones va última, pegada
    # a los botones. Antes el tip de /temas quedaba entre medio y cortaba la
    # relación entre la frase y lo que señalaba.
    welcome = cl.Message(
        content=(
            "## 👋 Hola, soy InverTranca AI\n\n"
            "Preguntame sobre tus documentos, analizá un ticker o subí tu portfolio.\n\n"
            "**Probá con:**\n"
            '- "Analizá META en diario"\n'
            '- "¿Qué es una caución?"\n'
            '- "¿Cómo está distribuida mi cartera?"\n'
            '- "Creá una alerta para AAPL mayor a 200"\n\n'
            "💡 Escribí `/temas` para ver qué documentos tenés cargados.\n\n"
            "⬇️ **O tocá uno de los botones de abajo** ⬇️"
        ),
        actions=actions,
    )
    await welcome.send()


# ── on_stop ───────────────────────────────────────────────────────────────


@cl.on_stop
async def stop() -> None:
    """Clean up when user stops generation."""
    logger.info("User stopped generation")


# ── action callbacks ──────────────────────────────────────────────────────


@cl.action_callback("quick_0")
async def on_quick_0(action: cl.Action) -> None:
    await _handle_quick_action(action, 0)


@cl.action_callback("quick_1")
async def on_quick_1(action: cl.Action) -> None:
    await _handle_quick_action(action, 1)


@cl.action_callback("quick_2")
async def on_quick_2(action: cl.Action) -> None:
    await _handle_quick_action(action, 2)


@cl.action_callback("quick_3")
async def on_quick_3(action: cl.Action) -> None:
    await _handle_quick_action(action, 3)


@cl.action_callback("topic_select")
async def on_topic_select(action: cl.Action) -> None:
    """Handle a click on one of the dynamic /temas topic buttons.

    Unlike ``_handle_quick_action`` (used by the 4 generic quick actions,
    which are intentionally incomplete prompts the user must finish), a
    topic button already carries a complete, ready-to-send question — so
    it goes straight to the agent instead of just prefilling the input.
    """
    payload = action.payload or {}
    message = payload.get("message", "")
    if not message:
        return
    await cl.Message(content=f"**{action.label}**").send()
    await _ask_agent(message)


_QUESTION_STARTERS = ("qué", "que", "cómo", "como", "cuál", "cual", "por qué", "para qué")


def _as_question(text: str) -> str:
    """Turn a bare concept into a question, leaving real questions alone.

    The string sent from here is also the string embedded for retrieval, so
    its wording decides what comes back. A lone term ("caución") does not
    retrieve its own document, and neither does a long prefix wrapped
    around it; "¿Qué es una caución?" does. Phrasing it as a question also
    carries the educativa keyword the router needs.

    Anything the user already wrote as a question is passed through: they
    know what they are asking better than a template does.
    """
    clean = text.strip().rstrip("?").rstrip("¿").strip()
    lowered = clean.lower()

    if "?" in text or lowered.startswith(_QUESTION_STARTERS):
        return text.strip()

    article = "" if lowered.startswith(("el ", "la ", "los ", "las ", "un ", "una ")) else "una "
    return f"¿Qué es {article}{clean}?"


async def _handle_quick_action(action: cl.Action, index: int) -> None:
    """Run the shortcut behind a quick-action button.

    A button whose query is already complete goes straight to the agent.
    One that needs a value asks for it with ``cl.AskUserMessage`` and then
    sends the finished question, so the click actually produces an answer.

    The previous version printed the query as an assistant message and left
    the user to copy it into the input box, because Chainlit offers no way
    to prefill that box — which made every one of these buttons a dead end.
    """
    spec = _QUICK_ACTIONS[index]

    ready_made = spec.get("message")
    if ready_made:
        await _ask_agent(ready_made)
        return

    answer = await cl.AskUserMessage(
        content=f"**{action.label}**\n\n{spec['prompt']}",
        timeout=300,
    ).send()

    if not answer:  # se agotó el tiempo o el usuario no respondió
        await cl.Message(
            content="Sin respuesta — tocá el botón otra vez cuando quieras."
        ).send()
        return

    value = (answer.get("output") or "").strip()
    if not value:
        return

    # El prompt de "Aprender concepto" sugiere /temas, así que hay que
    # atenderlo acá: reconstruir un cl.Message para reenviarlo a
    # handle_message no sirve, porque ese camino lee message.command y un
    # mensaje armado a mano no lo trae.
    if value.lstrip("/").strip().lower() == _TOPICS_COMMAND_ID.lower():
        await _handle_topics_command()
        return

    query = _as_question(value) if spec.get("as_question") else spec["template"].format(value)
    await _ask_agent(query)


async def _probe_api_health(attempts: int = 3, timeout: float = 8.0) -> dict[str, Any]:
    """Ask the API for its health, retrying while it may still be starting.

    A single 10s attempt reported "API no disponible" whenever the chat was
    opened right after a rebuild: the API loads embedding models and starts
    tracing before it answers, so the probe timed out on an API that was
    merely booting. The verdict then stuck for the whole session while
    every actual request worked. Retrying with a short backoff distinguishes
    "starting" from "down".
    """
    for attempt in range(attempts):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(f"{API_BASE}/health")
                if resp.status_code == 200:
                    return resp.json()
                return {"status": "unknown"}
        except Exception as exc:
            if attempt == attempts - 1:
                logger.info("La API no respondió al health check: %s", exc)
                return {"status": "unreachable"}
            await asyncio.sleep(2 * (attempt + 1))

    return {"status": "unreachable"}


# ── formato de fuentes ────────────────────────────────────────────────────

# Las citas llegan embebidas en la respuesta como [source: archivo, page N],
# el formato que el prompt le pide al LLM y que la puerta de evidencia
# verifica. Se reformatean acá y no en el prompt porque el modelo no es
# confiable para presentar: repetía el path completo del PDF por cada
# página citada, dejando tres líneas de ruido de máquina bajo la respuesta.
_CITATION_RE = re.compile(r"\[source:\s*([^\],]+?)\s*,\s*page\s*(\d+)\]", re.IGNORECASE)

# "Fuentes:" queda huérfano una vez que se quitan las citas que lo seguían.
_SOURCES_HEADING_RE = re.compile(r"\n*\**\s*fuentes\s*:?\s*\**\s*$", re.IGNORECASE)


def _pretty_document_name(source: str) -> str:
    """Turn a source path into a readable document title.

    ``03-bonos-hard-dollar/03-06 - Precio del Bono_ TIR Aplicada.pdf``
    becomes ``03-06 · Precio del Bono: TIR Aplicada``. The folder is
    dropped — it is already the category the topic was listed under — and
    the underscore convention used to stand in for a colon is restored.
    """
    name = Path(source).stem
    name = name.replace("_", ":").strip()
    # "03-06 - Título" → "03-06 · Título"
    return re.sub(r"^(\d+(?:-\d+)*)\s*-\s*", r"\1 · ", name)


def _split_sources(answer: str) -> tuple[str, str]:
    """Split *answer* into its body and a formatted sources block.

    Citations are grouped by document so a source quoted on three pages
    appears once with its three page numbers, instead of three times with
    the full path repeated.

    Returns:
        ``(body, sources_block)``. The block is an empty string when the
        answer carries no citations, so the caller can concatenate blindly.
    """
    citations = _CITATION_RE.findall(answer)
    if not citations:
        return answer.strip(), ""

    pages_by_doc: dict[str, list[int]] = {}
    for source, page in citations:
        pages = pages_by_doc.setdefault(source.strip(), [])
        if int(page) not in pages:
            pages.append(int(page))

    # El orden importa: al quitar las citas queda "Fuentes: , ," y el
    # encabezado solo se detecta al final del texto, así que primero hay
    # que barrer los restos de la enumeración y recién después el título.
    body = _CITATION_RE.sub("", answer)
    body = re.sub(r"[\s,;·]+$", "", body)
    body = _SOURCES_HEADING_RE.sub("", body)
    body = re.sub(r"[\s,;·]+$", "", body).strip()

    lines = ["\n\n---\n", "📚 **Fuentes**\n"]
    for source, pages in pages_by_doc.items():
        label = "págs." if len(pages) > 1 else "pág."
        numbers = ", ".join(str(p) for p in sorted(pages))
        lines.append(f"- **{_pretty_document_name(source)}** — {label} {numbers}")

    return body, "\n".join(lines)


async def _handle_topics_command() -> None:
    """Handle the /temas command: list topics grouped by category.

    Calls GET /library/topics on the backend — the categories and topics
    are fully dynamic (derived from the ingested PDFs' folder structure),
    never hardcoded here in the UI. Renders one ``cl.Message`` per
    category so its header stays visually attached to its own buttons,
    instead of one giant flat block.
    """
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{API_BASE}/library/topics")
            data = resp.json()
    except Exception as exc:
        logger.exception("/temas — error consultando /library/topics")
        await cl.Message(
            content=f"❌ No pude consultar los temas disponibles: {exc}"
        ).send()
        return

    # A failed request and an empty library are different situations and
    # must not be collapsed: telling someone to ingest documents when the
    # backend is actually broken sends them to fix the wrong problem — and
    # if they already ingested, the advice contradicts what they know.
    if not data.get("ok"):
        await cl.Message(
            content=(
                "❌ **No pude obtener los temas.**\n\n"
                f"{data.get('error', 'Error desconocido')}\n\n"
                "Los documentos que tengas cargados siguen ahí; falló la consulta."
            )
        ).send()
        return

    categories: list[dict[str, Any]] = data.get("data", {}).get("categories", [])

    if not categories:
        await cl.Message(
            content=(
                "📭 **Todavía no hay documentos cargados.**\n\n"
                "Corré uno de estos comandos para ingestar contenido:\n"
                "- `python3 scripts/demo.py` (demo completo con fixtures de ejemplo)\n"
                "- `python3 scripts/ingest_pdfs.py` (tus propios PDFs)"
            )
        ).send()
        return

    total_topics = sum(len(group.get("topics", [])) for group in categories)

    await cl.Message(
        content=(
            f"📚 **Temas disponibles** ({total_topics}) en {len(categories)} "
            "categorías. Hacé clic en uno o escribí tu propia pregunta."
        )
    ).send()

    for group in categories:
        category = group.get("category", "")
        topics = group.get("topics", [])
        actions = [
            cl.Action(
                name="topic_select",
                # "Explicame" y "material" son keywords de la intención
                # educativa. Sin ellas el router clasifica por lo que diga
                # el TÍTULO del documento: uno llamado "Precio del Bono…"
                # activaba la keyword "precio de" y la consulta terminaba
                # en análisis de activos en vez de en los documentos.
                payload={"message": f"Explicame este tema del material: {topic}"},
                label=f"📖 {topic}",
            )
            for topic in topics
        ]
        await cl.Message(
            content=f"### 📁 {category}",
            actions=actions,
        ).send()


# ── file upload ───────────────────────────────────────────────────────────


@cl.on_message
async def handle_message(message: cl.Message) -> None:
    """Route user message to the backend agent and stream the response.

    If the message has file attachments, upload them to /portfolio/upload
    first.  Otherwise, forward the text to /chat.
    """
    if message.command == _TOPICS_COMMAND_ID:
        await _handle_topics_command()
        return

    user_text = message.content.strip() if message.content else ""

    # ── handle file uploads ────────────────────────────────────────────
    if message.elements:
        for element in message.elements:
            if hasattr(element, "path") and element.path:
                original_name = getattr(element, "name", None) or Path(element.path).name
                await _upload_portfolio_file(element.path, original_name)

    if not user_text:
        await cl.Message(content="Escribí un mensaje o seleccioná una acción rápida.").send()
        return

    await _ask_agent(user_text)


async def _ask_agent(user_text: str) -> None:
    """Forward a (already complete) question to the backend agent and render the answer.

    Shared by the normal chat flow (``handle_message``) and by UI shortcuts
    that produce a ready-to-send question, like the ``/temas`` topic
    buttons — those must not require the user to re-type or resend
    anything.
    """
    thread_id = cl.user_session.get("id", "default")

    # Build context from sidebar text input if available
    context_extra = ""
    settings_widgets = cl.user_session.get("chat_settings")
    if settings_widgets and hasattr(settings_widgets, "settings"):
        ctx = settings_widgets.settings.get("context_text", "")
        if ctx:
            context_extra = f"\n\nContexto del usuario: {ctx}"

    full_message = user_text + context_extra

    msg = cl.Message(content="")
    await msg.send()

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(
                f"{API_BASE}/chat",
                json={"message": full_message, "thread_id": thread_id},
            )
            data = response.json()

            if data.get("ok"):
                answer = data["data"]["answer"]
                intent = data["data"].get("intent", "")
                evidence = "✅" if data["data"].get("evidence_passed") else "⚠️ sin validación"

                # Build the final content with metadata
                body, sources = _split_sources(answer)
                content = f"{body}{sources}\n\n---\n*Intención: {intent or '—'} · {evidence}*"
                msg.content = content
                await msg.update()
            else:
                msg.content = f"❌ Error: {data.get('error', 'Error desconocido')}"
                await msg.update()

    except httpx.ConnectError:
        msg.content = "❌ No puedo conectarme a la API. ¿Está corriendo `docker compose up`?"
        await msg.update()
    except httpx.TimeoutException:
        msg.content = "⏱️ La API tardó demasiado. Probá de nuevo con una consulta más corta."
        await msg.update()
    except Exception as exc:
        logger.exception("Chat error")
        msg.content = f"❌ Error inesperado: {exc}"
        await msg.update()


async def _upload_portfolio_file(file_path: str, original_name: str | None = None) -> None:
    """Upload an Excel/CSV file to the FastAPI portfolio endpoint.

    Args:
        file_path: Local temporary path provided by Chainlit.
        original_name: Original filename from the user's file; used for
            extension validation and for the multipart filename.
    """
    path = Path(file_path)
    display_name = original_name or path.name

    if not path.exists():
        await cl.Message(content=f"❌ Archivo no encontrado: {display_name}").send()
        return

    suffix = Path(display_name).suffix.lower()
    if suffix not in (".xlsx", ".csv"):
        await cl.Message(content=f"❌ Solo acepto archivos Excel (.xlsx) o CSV.").send()
        return

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            with open(path, "rb") as f:
                files = {"file": (display_name, f, "application/octet-stream")}
                resp = await client.post(f"{API_BASE}/portfolio/upload", files=files)
            data = resp.json()

            if data.get("ok"):
                summary = data["data"]
                msg = cl.Message(
                    content=(
                        f"✅ **Cartera cargada**\n\n"
                        f"{summary['message']}\n"
                        f"- Operaciones: {summary['inserted']}\n"
                        f"- Especies distintas: {summary['distinct_tickers']}\n"
                        f"- Omitidas: {summary['omitted']}"
                    )
                )
                await msg.send()
            else:
                await cl.Message(content=f"❌ Error al subir: {data.get('error', 'Desconocido')}").send()
    except Exception as exc:
        logger.exception("File upload failed")
        await cl.Message(content=f"❌ Error al subir archivo: {exc}").send()
