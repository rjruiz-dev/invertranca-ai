"""Regenerate the `sample-curso.pdf` RAG test fixture from plain text.

This script is the *source of truth* for `tests/fixtures/pdfs/sample-curso.pdf`.
Do not hand-edit the PDF's binary bytes — change the text below and re-run
this script instead.

IMPORTANT — synthetic content disclaimer:
    Every section body in `SECTIONS` is 100% invented by the project's
    engineering team for testing purposes. None of it is transcribed,
    paraphrased, or derived from the real (paid, copyrighted) course
    material that lives in `data/pdfs/` / `data/raw/` (both gitignored).
    Each topic below is a short, generic financial-education definition of
    the kind you'd find in any public introductory material — see the
    per-section comments for provenance notes.

Citation format:
    `agente/nodes.py` builds citations at answer time as
    `[source: <metadata.source>, page <metadata.page>]`, where `source`
    and `page` come purely from `retrieval/ingest.py` (the PDF filename and
    the physical page index) — NOT from any text inside the PDF. We still
    print that same `[source: sample-curso.pdf, page N]` marker at the end
    of every section body, matching the pre-existing fixture's style, so
    a human skimming the PDF sees the same citation the agent would
    eventually produce.

Usage:
    python tests/fixtures/generate_sample_curso_pdf.py
"""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF

FIXTURE_PATH = Path(__file__).resolve().parent / "pdfs" / "sample-curso.pdf"
SOURCE_NAME = "sample-curso.pdf"

TITLE = "InverTranca AI - Material de prueba"

INTRO_TEXT = (
    "Este es un documento de prueba para validar el pipeline de RAG de "
    "InverTranca AI. No contiene material real del curso, sino definiciones "
    "educativas de ejemplo que sirven para probar la búsqueda vectorial y "
    "las citas del agente."
)

# ─────────────────────────────────────────────────────────────────────────
# Sections — one per PDF page (after the intro page).
#
# `heading` is rendered in bold; `body` is the invented definition text.
# The trailing "[source: ..., page N]" marker is appended programmatically
# in `build_pdf()` using the real 1-based page number, so it always stays
# correct even if sections are reordered or new ones are inserted.
#
# Provenance: all bodies below are original text written for this fixture,
# inspired only by generic, publicly-known financial concepts (the kind of
# definitions found in any intro-to-investing glossary), never by the
# user's actual paid course material.
# ─────────────────────────────────────────────────────────────────────────
SECTIONS: list[dict[str, str]] = [
    {
        # Pre-existing topic (kept from the original fixture; accents were
        # restored — the prior ad-hoc generation tool appears to have
        # stripped them).
        "heading": "1. ¿Qué es una acción?",
        "body": (
            "Una acción representa una parte del capital social de una "
            "empresa. Cuando comprás una acción te convertís en accionista, "
            "lo que significa que tenés un derecho proporcional sobre los "
            "activos y las ganancias de la empresa. Las acciones se "
            "negocian en mercados de valores como la Bolsa de Comercio de "
            "Buenos Aires o bolsas internacionales. Las acciones pueden "
            "generar renta por dividendos o por diferencia de precio entre "
            "compra y venta."
        ),
    },
    {
        # Pre-existing topic (kept from the original fixture).
        "heading": "2. ¿Qué es una caución?",
        "body": (
            "Una caución bursátil es una operación de préstamo de dinero "
            "entre dos partes, garantizada con títulos valores. El "
            "colocador presta dinero y el tomador deja títulos como "
            "garantía. Es considerada una inversión de corto plazo, muy "
            "segura, porque los títulos quedan en garantía. El plazo va "
            "desde 1 día hasta 120 días y se opera en pesos dentro del "
            "horario bursátil."
        ),
    },
    {
        # New topic requested for Phase 1 of the demo plan.
        "heading": "3. ¿Qué son los CEDEARs?",
        "body": (
            "Un CEDEAR (Certificado de Depósito Argentino) es un "
            "instrumento que representa acciones de empresas extranjeras, "
            "pero cotiza en pesos dentro del mercado local. Permite "
            "invertir en compañías internacionales sin necesidad de abrir "
            "una cuenta en el exterior. El precio del CEDEAR sigue, en "
            "pesos, el valor de la acción subyacente ajustado por el tipo "
            "de cambio implícito. Por eso suele usarse como cobertura "
            "frente a la devaluación, aunque también está sujeto a la "
            "volatilidad del activo original."
        ),
    },
    {
        # New topic requested for Phase 1 of the demo plan.
        "heading": "4. ¿Qué son los bonos?",
        "body": (
            "Un bono es un instrumento de deuda: quien lo compra le presta "
            "dinero a un emisor (un Estado o una empresa) a cambio de "
            "recibir intereses periódicos, llamados cupones, y la "
            "devolución del capital al vencimiento. Los bonos soberanos "
            "argentinos pueden estar denominados en pesos o en dólares y "
            "su precio varía según la tasa de interés, el riesgo de "
            "default y el plazo restante. A mayor plazo y riesgo percibido "
            "del emisor, mayor suele ser la tasa exigida por el mercado."
        ),
    },
    {
        # New topic requested for Phase 1 of the demo plan.
        "heading": "5. ¿Qué son los FCI (Fondos Comunes de Inversión)?",
        "body": (
            "Un Fondo Común de Inversión (FCI) reúne el dinero de muchos "
            "inversores para que una sociedad gerente lo administre según "
            "una estrategia definida, invirtiendo en una canasta de "
            "activos como bonos, acciones o instrumentos del mercado de "
            "dinero. Cada inversor es dueño de una cantidad de "
            "cuotapartes, cuyo valor varía diariamente según el "
            "rendimiento de la cartera del fondo. Los FCI permiten "
            "diversificar con montos pequeños y suelen clasificarse por "
            "perfil de riesgo: money market, renta fija, renta variable o "
            "mixtos."
        ),
    },
    {
        # Expansion of the original fixture's brief "Conceptos básicos de
        # cartera" topic, per the Phase 1 task ("expandir lo que ya
        # existe").
        "heading": "6. Diversificación y concentración de riesgo",
        "body": (
            "Diversificar significa distribuir el capital entre distintos "
            "instrumentos, clases de activo y monedas para que ningún "
            "evento puntual afecte de forma severa a toda la cartera. Lo "
            "opuesto es la concentración: cuando una porción muy grande "
            "del capital está en una sola posición, sector o clase de "
            "activo, el riesgo específico de ese instrumento se vuelve "
            "también el riesgo de toda la cartera. Por ejemplo, una "
            "cartera con más del 50% en bonos de un mismo emisor, o con "
            "sobreexposición a CEDEARs de un solo sector, queda expuesta a "
            "que un evento negativo puntual golpee gran parte del "
            "patrimonio. Una buena práctica es fijar límites de "
            "concentración por posición (por ejemplo, no superar el 20% "
            "del total en un mismo instrumento) y revisar periódicamente "
            "la asignación entre clases de activo -acciones, bonos, "
            "CEDEARs, FCI- y entre monedas -pesos y dólares-."
        ),
    },
    {
        # New topic requested for Phase 1 of the demo plan.
        "heading": "7. ¿Qué es el dólar MEP?",
        "body": (
            'El dólar MEP (Mercado Electrónico de Pagos), también llamado '
            '"dólar bolsa", es un mecanismo legal para comprar dólares a '
            "través del mercado de capitales. Consiste en comprar un bono "
            "u otro activo en pesos y venderlo en dólares (respetando los "
            "plazos de tenencia mínima vigentes según la normativa), "
            "obteniendo así dólares acreditados en la cuenta comitente. Su "
            "cotización surge del cociente entre el precio en pesos y el "
            "precio en dólares del mismo instrumento, y suele diferir "
            "tanto del dólar oficial como del dólar informal."
        ),
    },
    {
        # New topic requested for Phase 1 of the demo plan.
        "heading": "8. Perfil de inversor",
        "body": (
            "El perfil de inversor describe la tolerancia al riesgo, el "
            "horizonte temporal y los objetivos financieros de una persona "
            "antes de definir en qué invertir. Se suele clasificar en "
            "conservador, moderado y agresivo. Un perfil conservador "
            "prioriza preservar el capital y acepta rendimientos más "
            "bajos, con mayor peso en instrumentos de renta fija de corto "
            "plazo y cauciones. Un perfil moderado busca un equilibrio "
            "entre riesgo y retorno, combinando bonos y algo de renta "
            "variable. Un perfil agresivo tolera mayor volatilidad a "
            "cambio de buscar rendimientos más altos en el largo plazo, "
            "con mayor exposición a acciones y CEDEARs. Conocer el propio "
            "perfil ayuda a evitar decisiones impulsivas frente a la "
            "volatilidad del mercado."
        ),
    },
    {
        # New topic requested for Phase 1 of the demo plan. Includes two
        # fully fictional example scenarios (fake ticker names "ZETA" and
        # "BONO-DEMO") so nothing here can be mistaken for real market data
        # or investment advice.
        "heading": "9. Análisis técnico",
        "body": (
            "El análisis técnico estudia el comportamiento histórico del "
            "precio y el volumen de un instrumento para identificar "
            "patrones que ayuden a anticipar movimientos futuros, a "
            "diferencia del análisis fundamental, que evalúa el valor de "
            "la empresa o el emisor. Dos herramientas básicas son los "
            "niveles de soporte y resistencia y el cruce de medias "
            "móviles.\n"
            "Escenario de ejemplo 1: si el CEDEAR ficticio \"ZETA\" viene "
            "subiendo y encuentra resistencia en $9.000 en tres "
            "oportunidades distintas sin poder superarla, un analista "
            "técnico podría esperar una corrección antes de tomar nuevas "
            "posiciones, salvo que el precio rompa ese nivel con un "
            "aumento notable de volumen.\n"
            "Escenario de ejemplo 2: si la media móvil de 20 ruedas de un "
            "bono ficticio \"BONO-DEMO\" cruza hacia arriba a la media "
            'móvil de 50 ruedas (un patrón conocido como "cruce dorado"), '
            "algunos analistas lo interpretan como una posible señal de "
            "cambio de tendencia alcista, aunque siempre debe combinarse "
            "con otras herramientas antes de decidir."
        ),
    },
]


def build_pdf() -> FPDF:
    """Assemble the full multi-page PDF in memory.

    Page 1 is the intro/disclaimer; each entry in `SECTIONS` becomes its
    own page (matching the original fixture's one-topic-per-page layout),
    so page numbers stay stable and predictable for citation testing.
    """
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(left=15, top=15, right=15)

    # ── page 1: title + disclaimer ──────────────────────────────────────
    pdf.add_page()
    pdf.set_font("Helvetica", style="B", size=14)
    pdf.multi_cell(0, 8, TITLE)
    pdf.ln(2)
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(0, 7, INTRO_TEXT)

    # ── one page per topic ───────────────────────────────────────────────
    for section in SECTIONS:
        pdf.add_page()
        page_number = pdf.page_no()

        pdf.set_font("Helvetica", style="B", size=13)
        pdf.multi_cell(0, 8, section["heading"])
        pdf.ln(1)

        pdf.set_font("Helvetica", size=11)
        body_with_citation = (
            f"{section['body']} "
            f"[source: {SOURCE_NAME}, page {page_number}]"
        )
        pdf.multi_cell(0, 7, body_with_citation)

    return pdf


def main() -> None:
    pdf = build_pdf()
    FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(FIXTURE_PATH))
    print(f"Wrote {pdf.page_no()} pages to {FIXTURE_PATH}")


if __name__ == "__main__":
    main()
