#!/usr/bin/env python3
"""One-command demo bootstrap for InverTranca AI.

Fase 2 of 4 of the "full demo" plan: leaves the project ready so another
developer — with no access to the real PDFs/portfolios under ``data/`` —
can try the whole pipeline end to end using only the synthetic fixtures
created in Fase 1 (``tests/fixtures/``).

Usage::

    python3 scripts/demo.py
    python3 scripts/demo.py --scenario bonos
    python3 scripts/demo.py --scenario cedears --vector-only
    python3 scripts/demo.py --skip-ingest --smoke-query "¿Qué es un CEDEAR?"

Three steps, run in order:

  1. Ingest ``tests/fixtures/pdfs/`` into the ChromaDB vector store, reusing
     the exact primitives ``scripts/ingest_pdfs.py`` uses (``retrieval.ingest``,
     ``retrieval.embedder``, ``retrieval.vector_store``) — no pipeline logic
     is duplicated here.
  2. Parse ``tests/fixtures/Cuenta_Corriente_Demo.xlsx`` and load one
     portfolio scenario for ``settings.DEMO_USER_ID`` via
     ``portfolio.parser`` + ``api.db``.
  3. Run one smoke-test query against the real retrieval pipeline (and,
     when an LLM key is configured, the full LangGraph agent).

Design decisions (see the docstrings below for the "why" of each):

  - Default scenario: ``mixta`` — see SCENARIOS below.
  - Smoke test: auto-detects whether ``settings.OPENAI_API_KEY`` is set.
    Without a key (or if the full-agent path raises for any reason), it
    falls back to a direct ``retrieval.vector_store.search`` call, which
    needs no LLM and always prints a clean, readable result — never a
    raw traceback. See ``run_smoke_test()``.
  - Re-ingestion does not duplicate: ``add_documents()`` in
    ``retrieval/vector_store.py`` deletes existing chunks matching the
    same ``source`` metadata before adding new ones, so running this
    script twice does not duplicate chunks in Chroma.
  - Re-running is NOT harmless, though. This script writes to the same
    ChromaDB collection and the same SQLite database the running app
    uses, and the app is single-user (every portfolio belongs to
    ``settings.DEMO_USER_ID``). Concretely:

      * ``insert_operaciones(..., user_id=...)`` DELETES every existing
        row for that user before inserting the scenario — on a machine
        with a real portfolio loaded, that portfolio is destroyed.
      * Fixture chunks land in the same collection as any real document
        already ingested, so retrieval can mix synthetic fixture text
        into answers about real material.

    Both are guarded — see ``describe_destructive_effects()``: the script
    inspects what is already there and REFUSES to run when it would
    destroy or contaminate existing data, unless ``--force`` is passed.
    With ``--force`` it still takes a consistent SQLite backup first
    (``backup_portfolio_db()``). ``--cleanup`` reverses an ingestion by
    deleting only the fixture chunks. On a fresh clone — no portfolio and
    nothing ingested — no guard trips and the demo runs unattended.
"""

from __future__ import annotations

import argparse
import logging
import shlex
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

# Ensure the project root is on sys.path when run directly
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config.logging_config import setup_logging  # noqa: E402
from config.settings import settings  # noqa: E402

setup_logging()
logger = logging.getLogger(__name__)

# ── fixture paths ────────────────────────────────────────────────────────
_FIXTURES_DIR = _PROJECT_ROOT / "tests" / "fixtures"
_DEFAULT_PDF_DIR = _FIXTURES_DIR / "pdfs"
_DEFAULT_XLSX_PATH = _FIXTURES_DIR / "Cuenta_Corriente_Demo.xlsx"

_SHEET_BONOS = "Cuenta Corriente PESOS 15-01-26"
_SHEET_CEDEARS = "Cuenta Corriente PESOS 16-01-26"
_SHEET_USD = "Cuenta Corriente USD 15-01-26"

# ── portfolio scenarios ──────────────────────────────────────────────────
# Each scenario lists the (sheet_name, moneda) pairs to parse and
# concatenate BEFORE a single insert_operaciones() call (see
# load_portfolio_scenario() for why concatenating matters).
#
# "mixta" combines the bonos leg (hoja 1, ARS) with the USD leg (hoja 3)
# rather than the cedears leg (hoja 2). Both combinations are safe from
# ticker/currency collisions (verified: hoja 3 has SPY/TXAR, which do not
# appear in either PESOS sheet). bonos+USD was chosen because it is the
# more representative narrative for an Argentine retail investor —
# ARS sovereign bonds plus a small USD-denominated bond/ETF leg — and
# because it lets the *default* scenario show both headline analytical
# features at once: a concentration warning (bonds ~93%) AND genuinely
# multi-currency operations (see the by_currency caveat below).
SCENARIOS: dict[str, dict] = {
    "bonos": {
        "sheets": [(_SHEET_BONOS, "ARS")],
        "description": "Concentración en bonos (ARS): TX28/GD41/S17A6 ~93% de la cartera",
    },
    "cedears": {
        "sheets": [(_SHEET_CEDEARS, "ARS")],
        "description": "Sobreexposición a CEDEARs (ARS): AAPL/MSFT/NVDA/GOOGL/MELI ~99%",
    },
    "mixta": {
        "sheets": [(_SHEET_BONOS, "ARS"), (_SHEET_USD, "USD")],
        "description": "Cartera mixta: bonos ARS concentrados + pierna USD (SPY/TXAR)",
    },
}

# Chosen as the most illustrative default: it is the only scenario that
# exercises the multi-sheet concatenation path (the trickiest part of the
# pipeline to get right — see load_portfolio_scenario()) while STILL
# triggering the concentration warning inherited from the bonos leg. A
# fresh run therefore demonstrates both flagship analysis features
# without the dev having to pass any flag.
DEFAULT_SCENARIO = "mixta"

# Matches the flow already documented in README's curl examples.
DEFAULT_SMOKE_QUERY = "¿Qué es una caución?"


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Bootstrap de un extremo a otro para probar InverTranca AI: "
            "ingesta RAG + portfolio demo + smoke test contra el pipeline real."
        ),
    )
    parser.add_argument(
        "--scenario",
        choices=sorted(SCENARIOS),
        default=DEFAULT_SCENARIO,
        help=f"Escenario de portfolio demo a cargar (default: {DEFAULT_SCENARIO})",
    )
    parser.add_argument(
        "--pdf-dir",
        default=str(_DEFAULT_PDF_DIR),
        help="Directorio de PDFs a ingerir (default: tests/fixtures/pdfs)",
    )
    parser.add_argument(
        "--xlsx-path",
        default=str(_DEFAULT_XLSX_PATH),
        help="Ruta del Excel de portfolio demo (default: tests/fixtures/Cuenta_Corriente_Demo.xlsx)",
    )
    parser.add_argument(
        "--smoke-query",
        default=DEFAULT_SMOKE_QUERY,
        help=f"Pregunta para el smoke test final (default: {DEFAULT_SMOKE_QUERY!r})",
    )
    parser.add_argument(
        "--skip-ingest",
        action="store_true",
        help="Saltea el paso 1 (ingesta de PDFs) — útil para iterar rápido sobre el portfolio",
    )
    parser.add_argument(
        "--vector-only",
        action="store_true",
        help="Fuerza el smoke test a búsqueda vectorial directa, sin pasar por el agente LLM",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "Corre aunque el demo vaya a reemplazar la cartera existente o a mezclar "
            "los PDFs fixture con documentos ya ingestados. Antes de escribir en la "
            "base hace un backup automático"
        ),
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help=(
            "Borra de ChromaDB únicamente los chunks de los PDFs fixture y termina, "
            "sin ingerir ni tocar la cartera. Revierte una corrida previa del demo"
        ),
    )
    return parser


def _print_header(title: str) -> None:
    """Print a visually distinct section header."""
    print(f"\n{'═' * 72}\n {title}\n{'═' * 72}")


def _rerun_with_force_command(args: argparse.Namespace) -> str:
    """Rebuild the user's own invocation, plus ``--force``.

    The guard prints this for the user to copy, so it must preserve every
    flag they actually passed. Printing only ``--scenario`` silently drops
    the rest: someone who ran ``--skip-ingest`` would be handed a command
    that re-runs the ingestion they deliberately skipped, and custom
    ``--pdf-dir``/``--xlsx-path`` values would revert to the defaults.
    Non-default values only, so the suggestion stays readable.
    """
    parts = ["python3 scripts/demo.py", f"--scenario {args.scenario}"]

    if args.skip_ingest:
        parts.append("--skip-ingest")
    if args.vector_only:
        parts.append("--vector-only")
    if args.pdf_dir != str(_DEFAULT_PDF_DIR):
        parts.append(f"--pdf-dir {shlex.quote(args.pdf_dir)}")
    if args.xlsx_path != str(_DEFAULT_XLSX_PATH):
        parts.append(f"--xlsx-path {shlex.quote(args.xlsx_path)}")
    if args.smoke_query != DEFAULT_SMOKE_QUERY:
        parts.append(f"--smoke-query {shlex.quote(args.smoke_query)}")

    parts.append("--force")
    return " ".join(parts)


# ═════════════════════════════════════════════════════════════════════════
#  Safety guards — inspect before writing
# ═════════════════════════════════════════════════════════════════════════
#
# Why these exist: this script shares its ChromaDB collection and SQLite
# database with the running app (there is no separate demo environment).
# On a fresh clone that is harmless — both are empty. On the maintainer's
# machine it is not: step 2 would delete a real portfolio and step 1 would
# mix synthetic fixture text into a collection of real documents.
#
# Rather than isolating the demo into its own collection/database — which
# would hide the demo data from the API and UI, defeating its purpose —
# the script inspects the current state and refuses to run when something
# would be lost. Fresh clones never trip these guards.


def _fixture_sources(pdf_dir: Path) -> list[str]:
    """Return the ``source`` metadata values the fixture PDFs will produce.

    Replicates the convention of ``retrieval.ingest.load_pdfs`` — the path
    of each PDF relative to *pdf_dir*, POSIX-style — without opening or
    parsing any file, so it stays cheap enough to run as a pre-flight
    check. Keep in sync with ``load_pdfs`` if that convention changes.
    """
    if not pdf_dir.is_dir():
        return []
    return [p.relative_to(pdf_dir).as_posix() for p in sorted(pdf_dir.rglob("*.pdf"))]


def _count_portfolio_rows() -> int | None:
    """Return how many operations are stored for ``settings.DEMO_USER_ID``.

    Three distinct outcomes, and the distinction is the whole point:

    - ``0``   — verified: there is nothing to lose (no database file yet, or
      the schema has not been created). This is the normal fresh-clone state.
    - ``N``   — verified: that many operations exist and would be deleted.
    - ``None`` — UNKNOWN: the database exists but could not be read.

    ``None`` must never be conflated with ``0``. The most likely cause of an
    unreadable database here is precisely the dangerous case: the running
    API container holds a lock on the same WAL-mode file (``docker-compose``
    bind-mounts ``./data`` into it), which means a portfolio very probably
    DOES exist. Returning ``0`` there would make every caller conclude
    "nothing to lose" and proceed to destroy it — the guard would fail open
    exactly in the scenario it exists for. Callers must treat ``None`` as
    "assume data is present".
    """
    db_path = Path(settings.SQLITE_PATH)
    if not db_path.exists():
        return 0

    try:
        with closing(sqlite3.connect(db_path)) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM operaciones WHERE user_id = ?",
                (settings.DEMO_USER_ID,),
            ).fetchone()
        return int(row[0]) if row else 0
    except sqlite3.OperationalError as exc:
        # "no such table" is the benign fresh-clone case: the file exists
        # (init_db may have created it) but the schema does not yet. Every
        # other OperationalError — locked, busy, corrupt, permissions — is
        # genuinely unknown territory.
        if "no such table" in str(exc).lower():
            return 0
        logger.warning("Could not read the portfolio, treating as unknown: %s", exc)
        return None
    except sqlite3.Error as exc:
        logger.warning("Could not read the portfolio, treating as unknown: %s", exc)
        return None


def describe_destructive_effects(pdf_dir: Path, skip_ingest: bool) -> list[str]:
    """Return one human-readable warning per piece of data this run would harm.

    An empty list means the run is non-destructive and can proceed
    unattended. Two distinct hazards are reported:

    1. **Portfolio replacement** — ``insert_operaciones()`` deletes every
       row of ``settings.DEMO_USER_ID`` before inserting the scenario, and
       the app is single-user, so any loaded portfolio is that user's.
    2. **Collection contamination** — documents already indexed whose
       ``source`` is not one of the fixtures stay in the collection
       alongside the fixture chunks, so retrieval can blend synthetic text
       into answers about real material. Reversible with ``--cleanup``.

    ChromaDB being unreachable is not treated as a hazard: it is reported
    as an un-verifiable check and step 1 will fail later with its own
    actionable message.
    """
    warnings: list[str] = []

    existing_rows = _count_portfolio_rows()
    if existing_rows is None:
        # Unknown, not empty — fail closed. See _count_portfolio_rows().
        warnings.append(
            f"No se pudo leer la cartera en {settings.SQLITE_PATH}, así que se asume "
            f"que TIENE datos.\n"
            f"     La causa más probable es que la app esté corriendo y tenga la base "
            f"tomada.\n"
            f"     Bajá los servicios (docker compose down) y volvé a intentar, o "
            f"revisá el log para el error exacto."
        )
    elif existing_rows:
        warnings.append(
            f"La cartera de user_id={settings.DEMO_USER_ID!r} tiene "
            f"{existing_rows} operaciones cargadas.\n"
            f"     El Paso 2 las BORRA para insertar el escenario demo "
            f"(se hace backup antes, pero la cartera activa queda reemplazada)."
        )

    if skip_ingest:
        return warnings

    from retrieval.vector_store import count_chunks_by_source

    try:
        indexed = count_chunks_by_source()
    except Exception as exc:
        logger.debug("Could not inspect ChromaDB: %s", exc)
        print(
            "ℹ️  No se pudo inspeccionar ChromaDB para verificar qué hay indexado "
            f"({exc}).\n   Se omite esa verificación."
        )
        return warnings

    fixtures = set(_fixture_sources(pdf_dir))
    foreign = {src: n for src, n in indexed.items() if src not in fixtures}
    if foreign:
        total = sum(foreign.values())
        preview = ", ".join(sorted(foreign)[:3])
        if len(foreign) > 3:
            preview += f", … (+{len(foreign) - 3} más)"
        warnings.append(
            f"La colección {settings.CHROMA_COLLECTION!r} ya tiene {total} chunks "
            f"de {len(foreign)} documentos que no son fixtures:\n"
            f"       {preview}\n"
            f"     El Paso 1 no los borra, pero deja los PDFs demo mezclados con "
            f"ellos y el RAG puede combinarlos en una misma respuesta.\n"
            f"     Reversible después con: python3 scripts/demo.py --cleanup"
        )

    return warnings


def backup_portfolio_db() -> Path | None:
    """Copy the SQLite database next to itself and return the backup path.

    Uses ``sqlite3.Connection.backup()`` rather than a file copy because
    the database runs in WAL mode (see ``api/db.py::get_connection``): a
    plain copy of the ``.db`` file can miss transactions still sitting in
    the ``-wal`` sidecar, producing a backup that silently lacks the most
    recent writes. The online-backup API checkpoints for us.

    The backup is named ``<db-name>-backup-<timestamp>`` — the suffix form
    matters, since ``.gitignore`` already excludes ``data/invertranca.db-*``
    (a rule written for the WAL sidecars). A name like
    ``invertranca.backup.db`` would fall OUTSIDE that rule and risk
    committing a real portfolio.

    That protection is path-dependent: the ignore rules are scoped to
    ``data/``. If ``settings.SQLITE_PATH`` points elsewhere, the backup
    lands next to it and no rule covers it, so a file full of real
    positions could be committed. Rather than silently relocating the
    backup away from its database, say so — see ``_warn_if_outside_data``.

    Returns:
        Path of the backup, or ``None`` if there was no database to back up.
    """
    db_path = Path(settings.SQLITE_PATH)
    if not db_path.exists():
        return None

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = db_path.with_name(f"{db_path.name}-backup-{stamp}")

    # The stamp has one-second resolution, so two runs inside the same
    # second would resolve to the same name and the second backup would
    # overwrite the first — destroying the very data it was taken to
    # protect. Never overwrite an existing backup; pick the next free name.
    attempt = 2
    while backup_path.exists():
        backup_path = db_path.with_name(f"{db_path.name}-backup-{stamp}-{attempt}")
        attempt += 1

    with closing(sqlite3.connect(db_path)) as src, closing(
        sqlite3.connect(backup_path)
    ) as dst:
        src.backup(dst)

    _warn_if_outside_data(backup_path)
    return backup_path


def _warn_if_outside_data(backup_path: Path) -> bool:
    """Warn when *backup_path* is not covered by the repo's ignore rules.

    ``.gitignore`` excludes ``data/invertranca.db-*`` and
    ``data/*.db-backup-*`` — both anchored to ``data/``. A backup outside
    that directory carries real portfolio data with no rule hiding it, and
    the whole point of the naming convention is to keep such a file out of
    a commit. Silence here would defeat it.

    Returns:
        ``True`` when a warning was printed (i.e. the path is unprotected).
    """
    data_dir = Path(settings.DATA_DIR).resolve()
    try:
        backup_path.resolve().relative_to(data_dir)
        return False
    except ValueError:
        print(
            f"   ⚠️  El backup quedó FUERA de {data_dir} porque SQLITE_PATH apunta "
            f"a otra ruta.\n"
            f"      Las reglas de .gitignore solo cubren data/, así que ese archivo "
            f"—con posiciones reales— NO está excluido de git.\n"
            f"      Movelo fuera del repo o agregá una regla antes de commitear."
        )
        logger.warning("Backup written outside DATA_DIR: %s", backup_path)
        return True


def cleanup_fixture_chunks(pdf_dir: Path) -> int:
    """Delete only the fixture PDFs' chunks from the collection.

    The inverse of step 1, and the reason contamination is a recoverable
    warning rather than a hard stop: because ``load_pdfs`` records each
    PDF's relative path as ``source`` metadata, fixture chunks can be
    identified and removed precisely, leaving every other indexed
    document untouched. Does not touch the portfolio.

    Returns:
        Number of chunks deleted.
    """
    from retrieval.vector_store import PartialDeletionError, delete_sources

    _print_header("Cleanup — borrar los chunks de los PDFs fixture")

    sources = _fixture_sources(pdf_dir)
    if not sources:
        print(f"⚠️  No se encontraron PDFs en {pdf_dir} — nada que borrar.")
        return 0

    print(f"   {len(sources)} PDFs fixture a limpiar de la colección:")
    for source in sources:
        print(f"     · {source}")

    try:
        deleted = delete_sources(sources)
    except PartialDeletionError as exc:
        # Deletion is not atomic: some sources were already removed. Say so
        # instead of reporting a blanket connection failure, which would
        # leave the user believing nothing changed.
        print(f"\n⚠️  Borrado incompleto: {exc.deleted} chunks eliminados antes de fallar.")
        print(f"   Fallaron: {', '.join(exc.failed_sources)}")
        print("   Volvé a correr --cleanup: es idempotente y retoma lo que falta.")
        sys.exit(1)
    except Exception as exc:
        print(f"❌ No se pudo conectar a ChromaDB: {exc}")
        print("   ¿Está corriendo el servicio? Probá: docker compose up -d chromadb")
        sys.exit(1)

    if deleted:
        print(
            f"\n✅ {deleted} chunks borrados de la colección "
            f"{settings.CHROMA_COLLECTION!r}. El resto quedó intacto."
        )
    else:
        print(
            f"\nℹ️  No había chunks de los fixtures en "
            f"{settings.CHROMA_COLLECTION!r} — nada para borrar."
        )
    print("   La cartera no se tocó (el cleanup solo afecta el vector store).")
    return deleted


# ═════════════════════════════════════════════════════════════════════════
#  Step 1 — RAG ingestion
# ═════════════════════════════════════════════════════════════════════════


def ingest_course_pdfs(pdf_dir: Path) -> None:
    """Ingest fixture PDFs into ChromaDB, reusing scripts/ingest_pdfs.py's pipeline.

    Re-running this is safe: ``retrieval.vector_store.add_documents``
    deletes existing chunks whose ``source`` metadata matches any source
    in the new batch before adding, so repeated runs replace rather than
    duplicate chunks for the same PDF files.
    """
    from retrieval.embedder import get_embedder
    from retrieval.ingest import load_pdfs, split_documents
    from retrieval.vector_store import add_documents

    _print_header("Paso 1/3 — Ingesta de PDFs del curso")

    docs = load_pdfs(str(pdf_dir))
    if not docs:
        print(f"⚠️  No se encontraron PDFs en {pdf_dir} — nada para ingerir.")
        return
    print(f"   {len(docs)} páginas cargadas desde {pdf_dir}")

    chunks = split_documents(docs)
    print(f"   {len(chunks)} chunks generados")

    try:
        embedder = get_embedder()
    except RuntimeError as exc:
        print(f"❌ No hay proveedor de embeddings disponible: {exc}")
        print("   Configurá GEMINI_API_KEY, o asegurate de tener acceso de red la")
        print("   primera vez para descargar el modelo local de HuggingFace.")
        sys.exit(1)

    try:
        count = add_documents(chunks, embedder)
    except Exception as exc:
        print(f"❌ No se pudo conectar a ChromaDB: {exc}")
        print("   ¿Está corriendo el servicio? Probá: docker compose up -d chromadb")
        sys.exit(1)

    print(
        f"✅ Ingesta completa: {count} chunks en la colección "
        f"'{settings.CHROMA_COLLECTION}' (re-ejecutar este paso reemplaza los "
        f"chunks existentes de cada PDF, no los duplica)."
    )


# ═════════════════════════════════════════════════════════════════════════
#  Step 2 — demo portfolio
# ═════════════════════════════════════════════════════════════════════════


def load_portfolio_scenario(scenario: str, xlsx_path: Path) -> dict:
    """Parse and load one demo portfolio scenario for settings.DEMO_USER_ID.

    Concatenates the ``ParsedRow`` lists from every sheet configured for
    *scenario* in SCENARIOS BEFORE calling ``insert_operaciones()`` a
    single time. This is required, not stylistic:
    ``insert_operaciones(conn, rows, user_id=...)`` deletes ALL existing
    rows for that ``user_id`` before inserting. Calling it once per sheet
    (e.g. once for the ARS leg, once for the USD leg) would have the
    second call silently wipe out the first sheet's rows, leaving only
    the last sheet loaded instead of a combined "mixta" portfolio.

    That same deletion is why this takes a backup first when a portfolio
    is already loaded: reaching this point means the user accepted the
    replacement via ``--force``, and the backup is what makes their
    decision reversible.
    """
    from api.db import get_connection, init_db
    from portfolio.parser import insert_operaciones, parse_excel

    _print_header("Paso 2/3 — Carga de portfolio demo")

    backup_path: Path | None = None

    # `!= 0` on purpose, so None (unknown) also triggers the backup: if we
    # could not confirm the portfolio is empty, we must assume it is not.
    if _count_portfolio_rows() != 0:
        try:
            backup_path = backup_portfolio_db()
        except sqlite3.Error as exc:
            # No backup means no safety net, and the next statement deletes
            # every row of this user — refuse rather than proceed blind.
            print(f"❌ No se pudo respaldar la cartera actual: {exc}")
            print("   No se insertó nada. Si la app está corriendo, probá:")
            print("     docker compose down && python3 scripts/demo.py --force")
            sys.exit(1)

        if backup_path:
            print(f"   💾 Backup de la cartera actual: {backup_path}")
            print("      Para restaurarla:")
            print(f"        cp {backup_path} {settings.SQLITE_PATH}")

    init_db()  # safe to call repeatedly — every CREATE uses IF NOT EXISTS

    # Parsing and writing get the same treatment as every other step in this
    # script: an actionable message instead of a traceback. A first-time user
    # running the demo should never have to read a Python stack trace to find
    # out that their spreadsheet is unreadable or the database is busy.
    rows = []
    try:
        for sheet_name, moneda in SCENARIOS[scenario]["sheets"]:
            sheet_rows = parse_excel(xlsx_path, moneda=moneda, sheet_name=sheet_name)
            rows.extend(sheet_rows)
            print(
                f"   · Hoja {sheet_name!r} (moneda={moneda}): "
                f"{len(sheet_rows)} filas parseadas"
            )
    except FileNotFoundError:
        print(f"❌ No encontré el Excel de portfolio demo: {xlsx_path}")
        print("   Se esperaba un fixture en tests/fixtures/. Regeneralo con:")
        print("     python3 tests/fixtures/generate_cuenta_corriente_demo_xlsx.py")
        sys.exit(1)
    except Exception as exc:
        print(f"❌ No se pudo leer {xlsx_path}: {exc}")
        print("   No se insertó nada; la cartera quedó como estaba.")
        sys.exit(1)

    try:
        with get_connection() as conn:
            count = insert_operaciones(conn, rows, user_id=settings.DEMO_USER_ID)
            conn.commit()
    except sqlite3.Error as exc:
        # insert_operaciones deletes before inserting, so a failure here can
        # leave the portfolio empty. Point at the backup taken above.
        print(f"❌ No se pudo escribir la cartera: {exc}")
        print("   Si la app está corriendo puede tener la base tomada:")
        print("     docker compose down")
        if backup_path is not None:
            print(f"   La cartera anterior está respaldada en: {backup_path}")
            print(f"   Para restaurarla: cp {backup_path} {settings.SQLITE_PATH}")
        sys.exit(1)

    print(f"✅ Escenario {scenario!r} cargado: {SCENARIOS[scenario]['description']}")
    print(
        f"   {count} operaciones insertadas para user_id={settings.DEMO_USER_ID!r} "
        f"(reemplaza cualquier carga previa de ese usuario — ver docstring)."
    )

    _report_portfolio_analysis()
    return {"count": count}


def _report_portfolio_analysis() -> None:
    """Print allocation and concentration analysis for the freshly loaded portfolio.

    Reuses adaptadores_mcp.tools.portfolio (the same MCP tools the agent
    calls), not a re-implementation of the analysis logic.
    """
    from adaptadores_mcp.tools.portfolio import analyze_concentration, calculate_portfolio_allocation

    alloc = calculate_portfolio_allocation(settings.DEMO_USER_ID)
    conc = analyze_concentration(settings.DEMO_USER_ID, threshold=settings.CONCENTRATION_THRESHOLD)

    if alloc["ok"] and alloc["data"]["by_ticker"]:
        print("\n   Asignación por ticker:")
        for ticker, pct in sorted(alloc["data"]["by_ticker"].items(), key=lambda kv: -kv[1]):
            print(f"     {ticker:<8} {pct:>6.2f}%")
        print(f"   Por clase de activo: {alloc['data']['by_asset_class']}")
        by_currency = alloc["data"]["by_currency"]
        print(f"   Por moneda: {by_currency}")
        if len(by_currency) > 1:
            print(
                "   ℹ️  Nota: by_currency suma montos brutos por moneda sin "
                "convertir por tipo de cambio — con una pierna USD chica frente "
                "a montos ARS grandes, el mix real puede verse como "
                "~99%/1% aunque la cartera sea genuinamente multi-moneda. "
                "Es una limitación conocida del pipeline (no del fixture)."
            )

    if conc["ok"] and conc["data"]["concentration_warning"]:
        print("\n   ⚠️  Alerta de concentración disparada:")
        for flag in conc["data"]["flags"]:
            print(f"     - {flag} (supera el umbral de {settings.CONCENTRATION_THRESHOLD:.0%})")
    elif conc["ok"]:
        print("\n   ✅ Sin alertas de concentración (ningún ticker supera el umbral).")


# ═════════════════════════════════════════════════════════════════════════
#  Step 3 — smoke test
# ═════════════════════════════════════════════════════════════════════════


def run_smoke_test(query: str, force_vector_only: bool) -> None:
    """Run one smoke-test query against the real pipeline.

    Design decision — full agent vs. direct vector search:

    The full LangGraph agent (``agente.build_graph``) is the more
    realistic demo: it exercises routing, retrieval, LLM-backed
    generation, and the evidence gate exactly as ``POST /chat`` does.
    However, its LLM calls (``agente.nodes._call_llm``) silently no-op
    when ``OPENAI_API_KEY`` is unset OR when the network/API call fails
    — returning the raw prompt (context chunks and all) as the "answer".
    That degrades gracefully (no traceback) but produces a confusing,
    unreadable result for a first-time dev with no keys configured yet.

    ``retrieval.vector_store.search`` needs no LLM at all and always
    prints a clean, deterministic result (the top-k retrieved chunks),
    so it is the more *robust* default when no LLM key is present.

    Resolution: auto-detect via ``settings.OPENAI_API_KEY``. Use the full
    agent when a key is configured (best demo value); otherwise — or if
    the agent path raises for any other reason — fall back to the direct
    vector search with a clear, non-alarming console message.
    """
    _print_header("Paso 3/3 — Smoke test contra el pipeline real")
    use_agent = bool(settings.OPENAI_API_KEY) and not force_vector_only

    if use_agent:
        try:
            _run_agent_smoke(query)
            return
        except Exception as exc:
            logger.warning("Smoke test con el agente completo falló: %s", exc)
            print(f"⚠️  El agente completo (LangGraph + LLM) falló: {exc}")
            print("   Usando fallback: búsqueda vectorial directa (sin LLM).\n")
    else:
        reason = "se pasó --vector-only" if force_vector_only else "OPENAI_API_KEY no está configurada"
        print(f"ℹ️  {reason} → usando búsqueda vectorial directa (no requiere LLM).\n")

    _run_vector_search_smoke(query)


def _run_agent_smoke(query: str) -> None:
    """Invoke the full LangGraph agent for *query* and print the answer."""
    from langchain_core.messages import AIMessage, HumanMessage

    from agente import build_graph, fresh_state

    graph = build_graph()
    state = fresh_state(query)
    state["messages"] = [HumanMessage(content=query)]
    result = graph.invoke(state, config={"configurable": {"thread_id": "demo-smoke-test"}})

    ai_msgs = [m for m in result.get("messages", []) if isinstance(m, AIMessage)]
    answer = ai_msgs[-1].content if ai_msgs else "No pude generar una respuesta."

    print(f"Pregunta: {query}")
    print(f"Intención detectada: {result.get('intent')}")
    print(f"Evidencia validada: {result.get('evidence_passed')}")
    print(f"\nRespuesta del agente:\n{answer}")


def _run_vector_search_smoke(query: str) -> None:
    """Run a direct vector-store search for *query* and print the top matches."""
    from retrieval.embedder import get_embedder
    from retrieval.vector_store import search

    try:
        embedder = get_embedder()
    except RuntimeError as exc:
        print(f"❌ No hay proveedor de embeddings disponible: {exc}")
        return

    try:
        results = search(query, embedder, k=3)
    except Exception as exc:
        print(f"❌ No se pudo conectar a ChromaDB: {exc}")
        print("   ¿Está corriendo el servicio? Probá: docker compose up -d chromadb")
        return

    print(f"Pregunta: {query}")
    if not results:
        print("⚠️  No se encontraron resultados — ¿se corrió el Paso 1 (ingesta)?")
        return

    print(f"\nTop {len(results)} fragmentos recuperados:")
    for i, doc in enumerate(results, 1):
        src = doc.metadata.get("source", "desconocido")
        pg = doc.metadata.get("page", "?")
        snippet = doc.page_content[:160].replace("\n", " ")
        print(f"  #{i} [source: {src}, page {pg}]\n     {snippet}…")


# ═════════════════════════════════════════════════════════════════════════
#  Entry point
# ═════════════════════════════════════════════════════════════════════════


def main() -> None:
    """Run the three-step demo bootstrap end to end.

    Two early exits before anything is written: ``--cleanup`` (which is a
    standalone operation, not a step of the demo) and the destructive-effect
    guard, which stops the run unless ``--force`` was passed.
    """
    parser = build_parser()
    args = parser.parse_args()

    if args.cleanup:
        cleanup_fixture_chunks(Path(args.pdf_dir))
        return

    print("InverTranca AI — bootstrap de demo (Fase 2/4)")
    print(f"Escenario de portfolio: {args.scenario}")

    hazards = describe_destructive_effects(Path(args.pdf_dir), args.skip_ingest)
    if hazards:
        if not args.force:
            _print_header("⚠️  Se detectaron datos existentes — no se escribió nada")
            for hazard in hazards:
                print(f"  • {hazard}")
            print(
                "\nEste script comparte la colección de ChromaDB y la base SQLite con "
                "la app,\nasí que no hay forma de correrlo sin afectar lo de arriba."
            )
            print("\nSi entendés el efecto y querés continuar:")
            print(f"  {_rerun_with_force_command(args)}")
            print("\nAntes de escribir en la base se hace un backup automático.")
            sys.exit(1)

        _print_header("⚠️  --force: continuando sobre datos existentes")
        for hazard in hazards:
            print(f"  • {hazard}")

    if not args.skip_ingest:
        ingest_course_pdfs(Path(args.pdf_dir))
    else:
        _print_header("Paso 1/3 — Ingesta de PDFs del curso")
        print("⏭️  Salteado (--skip-ingest).")

    load_portfolio_scenario(args.scenario, Path(args.xlsx_path))

    run_smoke_test(args.smoke_query, args.vector_only)

    _print_header("Demo lista")
    print("Probá el flujo completo vía la API con:")
    print('  curl -X POST http://localhost:8000/chat -H "Content-Type: application/json" \\')
    print(f'    -d \'{{"message":"{args.smoke_query}","thread_id":"demo","user_id":"{settings.DEMO_USER_ID}"}}\'')


if __name__ == "__main__":
    main()
