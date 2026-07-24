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

import logging
from pathlib import Path
from typing import Any

import chainlit as cl
import httpx

from config.settings import settings

logger = logging.getLogger(__name__)

API_BASE = f"http://{settings.API_HOST}:{settings.API_PORT}"

# ── quick-action definitions ──────────────────────────────────────────────

_QUICK_ACTIONS: list[dict[str, Any]] = [
    {"label": "🔍 Analizar activo", "message": "Analizá", "description": "Análisis técnico de un CEDEAR"},
    {"label": "📊 Revisar cartera", "message": "Analizá mi cartera", "description": "Concentración y distribución"},
    {"label": "📚 Aprender concepto", "message": "¿Qué es una caución?", "description": "Consultá los PDFs del curso"},
    {"label": "📎 Cargar contexto", "message": "Contexto: ", "description": "Agregá noticias o datos propios"},
]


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
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{API_BASE}/health")
            health = resp.json() if resp.status_code == 200 else {"status": "unknown"}
    except Exception:
        health = {"status": "unreachable"}

    footer = "🟢 API conectada" if health.get("status") == "ok" else "🔴 API no disponible"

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
    await _build_sidebar()

    # Quick action buttons
    actions = [
        cl.Action(
            name=f"quick_{i}",
            payload={"message": qa["message"]},
            label=qa["label"],
            description=qa["description"],
        )
        for i, qa in enumerate(_QUICK_ACTIONS)
    ]

    welcome = cl.Message(
        content=(
            "## 👋 Hola, soy InverTranca AI\n\n"
            "Preguntame sobre el curso, analizá un ticker o subí tu portfolio.\n\n"
            "**Probá con:**\n"
            '- "Analizá META en diario"\n'
            '- "¿Qué es una caución?"\n'
            '- "¿Cómo está distribuida mi cartera?"\n'
            '- "Creá una alerta para AAPL mayor a 200"\n\n'
            "⬇️ **O usá los botones rápidos de abajo** ⬇️"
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
    await _handle_quick_action(action, "Analizá")


@cl.action_callback("quick_1")
async def on_quick_1(action: cl.Action) -> None:
    await _handle_quick_action(action, "Analizá mi cartera")


@cl.action_callback("quick_2")
async def on_quick_2(action: cl.Action) -> None:
    await _handle_quick_action(action, "¿Qué es una caución?")


@cl.action_callback("quick_3")
async def on_quick_3(action: cl.Action) -> None:
    await _handle_quick_action(action, "Contexto: ")


async def _handle_quick_action(action: cl.Action, prefix: str) -> None:
    """Fill the input box with a prefilled message for the user to complete."""
    payload = action.payload or {}
    message = payload.get("message", prefix)
    await cl.Message(content=f"**{action.label}** — completá tu consulta:").send()
    # Chainlit doesn't have a direct way to set the input — send as user message
    # The user can edit and send
    msg = cl.Message(content=message if message.endswith(" ") else f"{message} ")
    await msg.send()


# ── file upload ───────────────────────────────────────────────────────────


@cl.on_message
async def handle_message(message: cl.Message) -> None:
    """Route user message to the backend agent and stream the response.

    If the message has file attachments, upload them to /portfolio/upload
    first.  Otherwise, forward the text to /chat.
    """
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

    # ── send to backend agent ──────────────────────────────────────────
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
                content = f"{answer}\n\n---\n*Intención: {intent or '—'} · {evidence}*"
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
