"""Unit tests for the safety guards in ``scripts/demo.py``.

The demo bootstrap writes to the same ChromaDB collection and SQLite
database the running app uses, so it can destroy a real portfolio and
contaminate a real document collection. These tests pin the behaviour of
the guards that prevent that:

- ``describe_destructive_effects`` must stay SILENT on a fresh clone (or
  the demo stops being a one-command bootstrap) and must SPEAK UP when
  real data is present (or the guard is worthless).
- ``backup_portfolio_db`` must produce a complete copy, under a filename
  that ``.gitignore`` already excludes.
- ``cleanup_fixture_chunks`` must delete only the fixtures' chunks.

ChromaDB is mocked throughout; the SQLite tests use real temporary
databases, since the WAL-consistency behaviour is the point.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from config.settings import settings
from scripts.demo import (
    _count_portfolio_rows,
    _fixture_sources,
    backup_portfolio_db,
    cleanup_fixture_chunks,
    describe_destructive_effects,
)

# ──────────────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────────────


@pytest.fixture
def portfolio_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Return a factory that creates a temp portfolio DB with *n* rows.

    Points ``settings.SQLITE_PATH`` at the temp file, so the functions
    under test operate on it instead of the developer's real database.
    """
    import sqlite3

    db_path = tmp_path / "invertranca.db"
    monkeypatch.setattr(settings, "SQLITE_PATH", str(db_path))

    def _create(rows: int, user_id: str | None = None) -> Path:
        uid = user_id if user_id is not None else settings.DEMO_USER_ID
        conn = sqlite3.connect(db_path)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS operaciones "
            "(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, ticker TEXT)"
        )
        conn.executemany(
            "INSERT INTO operaciones (user_id, ticker) VALUES (?, ?)",
            [(uid, f"TICK{i}") for i in range(rows)],
        )
        conn.commit()
        conn.close()
        return db_path

    return _create


@pytest.fixture
def fixture_pdf_dir(tmp_path: Path) -> Path:
    """Create a directory holding two fake PDFs, one inside a subfolder."""
    pdf_dir = tmp_path / "pdfs"
    (pdf_dir / "seccion-01").mkdir(parents=True)
    (pdf_dir / "sample-curso.pdf").write_bytes(b"%PDF-1.4 fake")
    (pdf_dir / "seccion-01" / "tema.pdf").write_bytes(b"%PDF-1.4 fake")
    return pdf_dir


# ──────────────────────────────────────────────────────────────────────
# _fixture_sources — must mirror retrieval.ingest.load_pdfs
# ──────────────────────────────────────────────────────────────────────


class TestFixtureSources:
    """Source-name derivation, which must match the ingestion convention.

    ``load_pdfs`` stores each PDF's path relative to the ingestion root as
    ``source`` metadata. ``_fixture_sources`` recreates those names without
    parsing the PDFs — if the two drift apart, the guard would compare
    against names that are not in the collection and the cleanup would
    delete nothing.
    """

    def test_returns_paths_relative_to_pdf_dir(self, fixture_pdf_dir: Path) -> None:
        assert _fixture_sources(fixture_pdf_dir) == [
            "sample-curso.pdf",
            "seccion-01/tema.pdf",
        ]

    def test_matches_load_pdfs_metadata(self, fixture_pdf_dir: Path) -> None:
        """The derived names must equal what load_pdfs actually writes."""
        from retrieval.ingest import load_pdfs

        # load_pdfs skips unreadable files with a warning, so a real PDF is
        # needed to compare against. Reuse the committed fixture, resolved
        # from PROJECT_ROOT so the test does not depend on the cwd.
        real_fixtures = settings.PROJECT_ROOT / "tests" / "fixtures" / "pdfs"
        docs = load_pdfs(real_fixtures)
        from_ingest = {doc.metadata["source"] for doc in docs}

        assert from_ingest == set(_fixture_sources(real_fixtures))

    def test_missing_directory_returns_empty(self, tmp_path: Path) -> None:
        assert _fixture_sources(tmp_path / "nope") == []


# ──────────────────────────────────────────────────────────────────────
# _count_portfolio_rows
# ──────────────────────────────────────────────────────────────────────


class TestCountPortfolioRows:
    """Row counting must never raise — a fresh clone has no DB at all."""

    def test_missing_database_returns_zero(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "SQLITE_PATH", str(tmp_path / "absent.db"))
        assert _count_portfolio_rows() == 0

    def test_database_without_schema_returns_zero(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An existing file with no ``operaciones`` table must not raise."""
        import sqlite3

        db_path = tmp_path / "empty.db"
        sqlite3.connect(db_path).close()
        monkeypatch.setattr(settings, "SQLITE_PATH", str(db_path))

        assert _count_portfolio_rows() == 0

    def test_counts_only_the_demo_user(self, portfolio_db) -> None:
        portfolio_db(5)
        portfolio_db(3, user_id="somebody-else")
        assert _count_portfolio_rows() == 5

    def test_unreadable_database_returns_none_not_zero(
        self, portfolio_db, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A locked/unreadable DB must report UNKNOWN (None), never 0.

        Regression guard for a fail-open defect: returning 0 here made
        describe_destructive_effects() report no hazard and
        load_portfolio_scenario() skip the backup, so the demo silently
        destroyed a real portfolio in exactly the situation the guard
        exists for (the running API holding a lock on the same WAL file).
        """
        import sqlite3 as sqlite3_mod

        portfolio_db(288)

        def _locked(*args, **kwargs):
            raise sqlite3_mod.OperationalError("database is locked")

        monkeypatch.setattr(sqlite3_mod, "connect", _locked)

        assert _count_portfolio_rows() is None

    def test_missing_table_still_returns_zero(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The benign fresh-clone case must stay 0, not become UNKNOWN.

        Counterpart to the test above: if "no such table" started returning
        None, every fresh clone would trip the guard and the demo would
        stop being a one-command bootstrap.
        """
        import sqlite3

        db_path = tmp_path / "schemaless.db"
        sqlite3.connect(db_path).close()
        monkeypatch.setattr(settings, "SQLITE_PATH", str(db_path))

        assert _count_portfolio_rows() == 0


# ──────────────────────────────────────────────────────────────────────
# describe_destructive_effects — the guard itself
# ──────────────────────────────────────────────────────────────────────


class TestDescribeDestructiveEffects:
    """The guard's two hazards, and its silence when there is no hazard."""

    def test_fresh_clone_reports_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fixture_pdf_dir: Path
    ) -> None:
        """No portfolio + empty collection ⇒ the demo runs unattended."""
        monkeypatch.setattr(settings, "SQLITE_PATH", str(tmp_path / "absent.db"))
        with patch("retrieval.vector_store.count_chunks_by_source", return_value={}):
            assert describe_destructive_effects(fixture_pdf_dir, skip_ingest=False) == []

    def test_existing_portfolio_is_reported(
        self, portfolio_db, fixture_pdf_dir: Path
    ) -> None:
        portfolio_db(288)
        with patch("retrieval.vector_store.count_chunks_by_source", return_value={}):
            hazards = describe_destructive_effects(fixture_pdf_dir, skip_ingest=False)

        assert len(hazards) == 1
        assert "288" in hazards[0]
        assert "BORRA" in hazards[0]

    def test_foreign_documents_are_reported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fixture_pdf_dir: Path
    ) -> None:
        """Indexed documents that are not fixtures mean contamination risk."""
        monkeypatch.setattr(settings, "SQLITE_PATH", str(tmp_path / "absent.db"))
        indexed = {"03-bonos/clase-01.pdf": 40, "04-cedears/clase-02.pdf": 12}

        with patch(
            "retrieval.vector_store.count_chunks_by_source", return_value=indexed
        ):
            hazards = describe_destructive_effects(fixture_pdf_dir, skip_ingest=False)

        assert len(hazards) == 1
        assert "52" in hazards[0]  # 40 + 12 chunks
        assert "--cleanup" in hazards[0]

    def test_already_ingested_fixtures_are_not_a_hazard(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fixture_pdf_dir: Path
    ) -> None:
        """Re-running the demo over its own chunks is safe — stay silent."""
        monkeypatch.setattr(settings, "SQLITE_PATH", str(tmp_path / "absent.db"))
        indexed = {"sample-curso.pdf": 20, "seccion-01/tema.pdf": 8}

        with patch(
            "retrieval.vector_store.count_chunks_by_source", return_value=indexed
        ):
            assert describe_destructive_effects(fixture_pdf_dir, skip_ingest=False) == []

    def test_skip_ingest_does_not_inspect_chromadb(
        self, portfolio_db, fixture_pdf_dir: Path
    ) -> None:
        """With --skip-ingest there is no contamination risk to check for."""
        portfolio_db(10)
        with patch("retrieval.vector_store.count_chunks_by_source") as mock_count:
            hazards = describe_destructive_effects(fixture_pdf_dir, skip_ingest=True)

        mock_count.assert_not_called()
        assert len(hazards) == 1  # only the portfolio hazard

    def test_unreadable_portfolio_is_reported_as_a_hazard(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fixture_pdf_dir: Path
    ) -> None:
        """UNKNOWN portfolio state must block, not pass silently.

        The guard's job is to protect data it cannot see. If it treated
        "could not read the database" as "database is empty", it would wave
        through the destructive path precisely when a portfolio most likely
        exists (the app holding the file lock).
        """
        monkeypatch.setattr("scripts.demo._count_portfolio_rows", lambda: None)
        with patch("retrieval.vector_store.count_chunks_by_source", return_value={}):
            hazards = describe_destructive_effects(fixture_pdf_dir, skip_ingest=False)

        assert len(hazards) == 1
        assert "No se pudo leer la cartera" in hazards[0]

    def test_unreachable_chromadb_is_not_a_hazard(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fixture_pdf_dir: Path
    ) -> None:
        """A down vector store must degrade, not crash and not invent a hazard."""
        monkeypatch.setattr(settings, "SQLITE_PATH", str(tmp_path / "absent.db"))
        with patch(
            "retrieval.vector_store.count_chunks_by_source",
            side_effect=ValueError("Could not connect to a Chroma server"),
        ):
            assert describe_destructive_effects(fixture_pdf_dir, skip_ingest=False) == []


# ──────────────────────────────────────────────────────────────────────
# backup_portfolio_db
# ──────────────────────────────────────────────────────────────────────


class TestBackupPortfolioDb:
    """Backups must be complete and must never be committable."""

    def test_no_database_returns_none(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "SQLITE_PATH", str(tmp_path / "absent.db"))
        assert backup_portfolio_db() is None

    def test_backup_contains_every_row(self, portfolio_db) -> None:
        import sqlite3

        portfolio_db(288)
        backup_path = backup_portfolio_db()

        assert backup_path is not None
        rows = sqlite3.connect(backup_path).execute(
            "SELECT COUNT(*) FROM operaciones WHERE user_id = ?",
            (settings.DEMO_USER_ID,),
        ).fetchone()[0]
        assert rows == 288

    def test_second_backup_in_same_second_does_not_overwrite(
        self, portfolio_db
    ) -> None:
        """Two backups must never resolve to the same path.

        The timestamp has one-second resolution, so without a collision
        guard a second run inside the same second would overwrite — and
        therefore destroy — the backup taken moments earlier.
        """
        portfolio_db(5)
        first = backup_portfolio_db()
        second = backup_portfolio_db()

        assert first is not None and second is not None
        assert first != second
        assert first.exists() and second.exists()

    def test_backup_outside_data_dir_warns(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
    ) -> None:
        """A backup the ignore rules cannot cover must announce itself.

        The naming convention only protects files under ``data/``. If
        SQLITE_PATH is reconfigured elsewhere, the backup carries real
        positions with no ignore rule hiding it — staying silent there
        undoes the reason the convention exists.
        """
        import sqlite3

        outside = tmp_path / "elsewhere"
        outside.mkdir()
        db_path = outside / "invertranca.db"
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE operaciones (id INTEGER, user_id TEXT)")
        conn.commit()
        conn.close()

        monkeypatch.setattr(settings, "SQLITE_PATH", str(db_path))
        monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")

        backup_path = backup_portfolio_db()

        assert backup_path is not None
        captured = capsys.readouterr().out
        assert "FUERA" in captured
        assert "gitignore" in captured

    def test_backup_inside_data_dir_stays_quiet(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
    ) -> None:
        """The normal case must not print a scary warning."""
        import sqlite3

        data_dir = tmp_path / "data"
        data_dir.mkdir()
        db_path = data_dir / "invertranca.db"
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE operaciones (id INTEGER, user_id TEXT)")
        conn.commit()
        conn.close()

        monkeypatch.setattr(settings, "SQLITE_PATH", str(db_path))
        monkeypatch.setattr(settings, "DATA_DIR", data_dir)

        backup_portfolio_db()

        assert "FUERA" not in capsys.readouterr().out

    def test_backup_name_stays_within_the_gitignore_rule(self, portfolio_db) -> None:
        """Regression guard: the backup must match ``data/invertranca.db-*``.

        ``.gitignore`` excludes the database and its sidecars via that
        pattern. Naming a backup ``invertranca.backup.db`` instead would
        fall outside it and a real portfolio could be committed — the exact
        data-exposure this project is careful to avoid. The name must
        therefore keep the full database filename as its prefix.
        """
        db_path = portfolio_db(1)
        backup_path = backup_portfolio_db()

        assert backup_path is not None
        assert backup_path.name.startswith(f"{db_path.name}-backup-")
        assert backup_path.parent == db_path.parent


# ──────────────────────────────────────────────────────────────────────
# load_portfolio_scenario — the backup-before-delete contract
# ──────────────────────────────────────────────────────────────────────


class TestLoadPortfolioScenarioSafety:
    """The ordering contract that protects an existing portfolio.

    These tests call the REAL load_portfolio_scenario. Every other test
    that reaches the write path replaces it with a MagicMock, which is why
    a fail-open defect in this exact ordering shipped undetected once.
    """

    @pytest.fixture(autouse=True)
    def _stub_io(self, monkeypatch: pytest.MonkeyPatch):
        """Stub the parsing/DB/analysis edges, keep the ordering logic real."""
        import scripts.demo as demo

        self.calls: list[str] = []

        monkeypatch.setattr(demo, "_report_portfolio_analysis", lambda: None)
        monkeypatch.setattr(
            "api.db.init_db", lambda: self.calls.append("init_db")
        )
        monkeypatch.setattr("portfolio.parser.parse_excel", lambda *a, **k: [])
        monkeypatch.setattr(
            "portfolio.parser.insert_operaciones",
            lambda *a, **k: self.calls.append("insert") or 0,
        )
        monkeypatch.setattr("api.db.get_connection", lambda: MagicMock())
        return self.calls

    def test_backup_runs_before_the_destructive_insert(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """With a portfolio present, the backup must precede the insert."""
        import scripts.demo as demo

        monkeypatch.setattr(demo, "_count_portfolio_rows", lambda: 288)
        monkeypatch.setattr(
            demo,
            "backup_portfolio_db",
            lambda: self.calls.append("backup") or tmp_path / "bkp",
        )

        demo.load_portfolio_scenario("bonos", tmp_path / "x.xlsx")

        assert "backup" in self.calls and "insert" in self.calls
        assert self.calls.index("backup") < self.calls.index("insert")

    def test_unknown_portfolio_state_still_triggers_a_backup(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """None (unknown) must be treated like "data present", not like 0."""
        import scripts.demo as demo

        monkeypatch.setattr(demo, "_count_portfolio_rows", lambda: None)
        monkeypatch.setattr(
            demo,
            "backup_portfolio_db",
            lambda: self.calls.append("backup") or tmp_path / "bkp",
        )

        demo.load_portfolio_scenario("bonos", tmp_path / "x.xlsx")

        assert "backup" in self.calls

    def test_failed_backup_aborts_before_inserting(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """No backup means no safety net — refuse instead of deleting rows."""
        import sqlite3 as sqlite3_mod

        import scripts.demo as demo

        monkeypatch.setattr(demo, "_count_portfolio_rows", lambda: 288)

        def _fail():
            raise sqlite3_mod.OperationalError("database is locked")

        monkeypatch.setattr(demo, "backup_portfolio_db", _fail)

        with pytest.raises(SystemExit) as exc_info:
            demo.load_portfolio_scenario("bonos", tmp_path / "x.xlsx")

        assert exc_info.value.code == 1
        assert "insert" not in self.calls

    def test_empty_portfolio_skips_the_backup(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A verified-empty portfolio needs no backup — fresh-clone path."""
        import scripts.demo as demo

        monkeypatch.setattr(demo, "_count_portfolio_rows", lambda: 0)
        monkeypatch.setattr(
            demo, "backup_portfolio_db", lambda: self.calls.append("backup")
        )

        demo.load_portfolio_scenario("bonos", tmp_path / "x.xlsx")

        assert "backup" not in self.calls
        assert "insert" in self.calls


# ──────────────────────────────────────────────────────────────────────
# cleanup_fixture_chunks
# ──────────────────────────────────────────────────────────────────────


class TestCleanupFixtureChunks:
    """Cleanup is what makes contamination recoverable instead of permanent."""

    def test_deletes_only_the_fixture_sources(self, fixture_pdf_dir: Path) -> None:
        with patch("retrieval.vector_store.delete_sources") as mock_delete:
            mock_delete.return_value = 28
            deleted = cleanup_fixture_chunks(fixture_pdf_dir)

        assert deleted == 28
        mock_delete.assert_called_once_with(
            ["sample-curso.pdf", "seccion-01/tema.pdf"]
        )

    def test_no_fixtures_found_deletes_nothing(self, tmp_path: Path) -> None:
        with patch("retrieval.vector_store.delete_sources") as mock_delete:
            assert cleanup_fixture_chunks(tmp_path / "nope") == 0

        mock_delete.assert_not_called()

    def test_unreachable_chromadb_exits_with_error(self, fixture_pdf_dir: Path) -> None:
        """A connection failure must exit cleanly, not dump a traceback."""
        with patch(
            "retrieval.vector_store.delete_sources",
            side_effect=ValueError("Could not connect to a Chroma server"),
        ):
            with pytest.raises(SystemExit) as exc_info:
                cleanup_fixture_chunks(fixture_pdf_dir)

        assert exc_info.value.code == 1


# ──────────────────────────────────────────────────────────────────────
# CLI wiring
# ──────────────────────────────────────────────────────────────────────


class TestRerunCommandSuggestion:
    """The copy-paste command must reproduce what the user actually ran.

    The guard prints it as the way forward, so dropping a flag makes the
    suggestion do something the user did not ask for — re-running an
    ingestion they skipped, or reading the default fixtures instead of the
    paths they supplied.
    """

    @staticmethod
    def _args(**overrides):
        from scripts.demo import build_parser

        argv: list[str] = []
        for flag, value in overrides.items():
            name = "--" + flag.replace("_", "-")
            argv.append(name) if value is True else argv.extend([name, str(value)])
        return build_parser().parse_args(argv)

    def test_defaults_stay_minimal(self) -> None:
        from scripts.demo import _rerun_with_force_command

        command = _rerun_with_force_command(self._args())

        assert command == "python3 scripts/demo.py --scenario mixta --force"

    def test_skip_ingest_is_preserved(self) -> None:
        """The regression this test exists for: silently re-ingesting."""
        from scripts.demo import _rerun_with_force_command

        command = _rerun_with_force_command(self._args(skip_ingest=True))

        assert "--skip-ingest" in command
        assert "--force" in command

    def test_custom_paths_are_preserved_and_quoted(self) -> None:
        from scripts.demo import _rerun_with_force_command

        command = _rerun_with_force_command(
            self._args(pdf_dir="/tmp/mis pdfs", xlsx_path="/tmp/cartera.xlsx")
        )

        assert "'/tmp/mis pdfs'" in command  # space-safe
        assert "/tmp/cartera.xlsx" in command

    def test_scenario_and_smoke_query_are_preserved(self) -> None:
        from scripts.demo import _rerun_with_force_command

        command = _rerun_with_force_command(
            self._args(scenario="cedears", smoke_query="¿Qué es un CEDEAR?")
        )

        assert "--scenario cedears" in command
        assert "¿Qué es un CEDEAR?" in command

    def test_vector_only_is_preserved(self) -> None:
        from scripts.demo import _rerun_with_force_command

        assert "--vector-only" in _rerun_with_force_command(
            self._args(vector_only=True)
        )


class TestLoadPortfolioScenarioFailures:
    """Failures in step 2 must explain themselves, not dump a traceback."""

    @pytest.fixture(autouse=True)
    def _no_portfolio(self, monkeypatch, tmp_path):
        """Start from a verified-empty portfolio so no backup is attempted."""
        import scripts.demo as demo

        monkeypatch.setattr(demo, "_count_portfolio_rows", lambda: 0)
        monkeypatch.setattr(demo, "_report_portfolio_analysis", lambda: None)
        monkeypatch.setattr("api.db.init_db", lambda: None)

    def test_missing_excel_exits_with_guidance(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        import scripts.demo as demo

        monkeypatch.setattr(
            "portfolio.parser.parse_excel",
            MagicMock(side_effect=FileNotFoundError("no such file")),
        )

        with pytest.raises(SystemExit) as exc_info:
            demo.load_portfolio_scenario("bonos", tmp_path / "absent.xlsx")

        assert exc_info.value.code == 1

    def test_unreadable_excel_exits_without_writing(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """A corrupt spreadsheet must not reach the destructive insert."""
        import scripts.demo as demo

        monkeypatch.setattr(
            "portfolio.parser.parse_excel",
            MagicMock(side_effect=ValueError("not a zip file")),
        )
        insert = MagicMock()
        monkeypatch.setattr("portfolio.parser.insert_operaciones", insert)

        with pytest.raises(SystemExit) as exc_info:
            demo.load_portfolio_scenario("bonos", tmp_path / "corrupt.xlsx")

        assert exc_info.value.code == 1
        insert.assert_not_called()

    def test_locked_database_exits_with_guidance(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        import sqlite3 as sqlite3_mod

        import scripts.demo as demo

        monkeypatch.setattr("portfolio.parser.parse_excel", lambda *a, **k: [])
        monkeypatch.setattr(
            "api.db.get_connection",
            MagicMock(side_effect=sqlite3_mod.OperationalError("database is locked")),
        )

        with pytest.raises(SystemExit) as exc_info:
            demo.load_portfolio_scenario("bonos", tmp_path / "x.xlsx")

        assert exc_info.value.code == 1


class TestCliWiring:
    """The flags exist and default to the safe (non-destructive) value."""

    def test_force_and_cleanup_default_to_false(self) -> None:
        from scripts.demo import build_parser

        args = build_parser().parse_args([])
        assert args.force is False
        assert args.cleanup is False

    def test_main_aborts_when_hazards_and_no_force(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without --force, a hazard stops the run before anything is written."""
        import scripts.demo as demo

        monkeypatch.setattr(sys, "argv", ["demo.py"])
        monkeypatch.setattr(
            demo, "describe_destructive_effects", lambda *a, **k: ["hazard"]
        )
        ingest = MagicMock()
        load = MagicMock()
        monkeypatch.setattr(demo, "ingest_course_pdfs", ingest)
        monkeypatch.setattr(demo, "load_portfolio_scenario", load)

        with pytest.raises(SystemExit) as exc_info:
            demo.main()

        assert exc_info.value.code == 1
        ingest.assert_not_called()
        load.assert_not_called()

    def test_main_proceeds_with_force(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """With --force the same hazard is printed but the run continues."""
        import scripts.demo as demo

        monkeypatch.setattr(sys, "argv", ["demo.py", "--force", "--skip-ingest"])
        monkeypatch.setattr(
            demo, "describe_destructive_effects", lambda *a, **k: ["hazard"]
        )
        load = MagicMock()
        smoke = MagicMock()
        monkeypatch.setattr(demo, "load_portfolio_scenario", load)
        monkeypatch.setattr(demo, "run_smoke_test", smoke)

        demo.main()

        load.assert_called_once()
        smoke.assert_called_once()

    def test_cleanup_skips_the_demo_steps(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """--cleanup is a standalone operation: no ingest, no portfolio write."""
        import scripts.demo as demo

        monkeypatch.setattr(sys, "argv", ["demo.py", "--cleanup"])
        cleanup = MagicMock(return_value=0)
        ingest = MagicMock()
        load = MagicMock()
        monkeypatch.setattr(demo, "cleanup_fixture_chunks", cleanup)
        monkeypatch.setattr(demo, "ingest_course_pdfs", ingest)
        monkeypatch.setattr(demo, "load_portfolio_scenario", load)

        demo.main()

        cleanup.assert_called_once()
        ingest.assert_not_called()
        load.assert_not_called()
