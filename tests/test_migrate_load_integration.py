"""Migrations and loading against a real PostgreSQL. Each test module gets a fresh database."""

import os
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from ai_banking.datagen.build import POSTING_COLUMNS, build
from ai_banking.ledger.check import check_posting
from ai_banking.ledger.rules import load_register
from ai_banking.ledger.store import fetch_postings
from ai_banking.load import LoadError, load
from ai_banking.migrate import MigrationError, migrate
from ai_banking.paths import MIGRATIONS_DIR

pytestmark = pytest.mark.integration

ADMIN_URL = os.environ.get("TEST_DATABASE_URL")
if not ADMIN_URL:
    pytest.skip("TEST_DATABASE_URL is not set", allow_module_level=True)


@pytest.fixture
def fresh_db() -> Iterator[str]:
    assert ADMIN_URL
    name = f"ai_banking_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield make_conninfo(ADMIN_URL, dbname=name)
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("data")
    build(42, root / "out", root / "golden")
    return root / "out"


def test_migrations_apply_once(fresh_db: str) -> None:
    assert migrate(fresh_db) == ["0001_pgvector", "0002_ledger"]
    assert migrate(fresh_db) == []


def test_an_edited_migration_is_refused(fresh_db: str, tmp_path: Path) -> None:
    for f in MIGRATIONS_DIR.glob("*.sql"):
        shutil.copy(f, tmp_path / f.name)
    migrate(fresh_db, tmp_path)
    edited = tmp_path / "0002_ledger.sql"
    edited.write_text(edited.read_text() + "\n-- an innocent comment\n")
    with pytest.raises(MigrationError, match="edited after it was applied"):
        migrate(fresh_db, tmp_path)


def test_load_round_trip_keeps_every_planted_error_and_no_ground_truth(
    fresh_db: str, data_dir: Path
) -> None:
    migrate(fresh_db)
    counts = load(fresh_db, data_dir)
    assert counts["postings"] > 20_000 and counts["documents"] == 35

    with pytest.raises(LoadError, match="--replace"):
        load(fresh_db, data_dir)
    assert load(fresh_db, data_dir, replace=True) == counts

    golden = data_dir.parent / "golden" / "planted_errors.jsonl"
    planted = {
        (line.split('"posting_id": "')[1].split('"')[0], line.split('"kind": "')[1].split('"')[0])
        for line in golden.read_text().splitlines()
    }
    register = load_register()
    with psycopg.connect(fresh_db) as conn:
        postings = fetch_postings(conn)
        columns = {
            (str(t), str(c))
            for t, c in conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns"
                " WHERE table_schema = 'public'"
            ).fetchall()
        }
    found = {(p.posting_id, v.kind) for p in postings for v in check_posting(p, register)}
    assert found == planted
    # The ground truth stays in evals/golden: the postings carry nothing beyond the CSV columns,
    # and no table or column is named after errors or expectations.
    assert {c for t, c in columns if t == "postings"} == set(POSTING_COLUMNS)
    names = {t for t, _ in columns} | {c for _, c in columns}
    assert not [n for n in names if any(w in n for w in ("planted", "expected", "golden", "error"))]
