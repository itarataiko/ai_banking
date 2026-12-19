"""Migrations and loading against a real PostgreSQL. Each test module gets a fresh database."""

import shutil
from pathlib import Path

import psycopg
import pytest

from ai_banking.datagen.build import POSTING_COLUMNS
from ai_banking.ledger.check import check_posting
from ai_banking.ledger.rules import load_register
from ai_banking.ledger.store import fetch_postings
from ai_banking.load import LoadError, load
from ai_banking.migrate import MigrationError, migrate
from ai_banking.paths import MIGRATIONS_DIR

pytestmark = pytest.mark.integration


def test_migrations_apply_once(fresh_db: str) -> None:
    assert migrate(fresh_db) == [
        "0001_pgvector",
        "0002_ledger",
        "0003_rag",
        "0004_agent",
        "0005_security",
    ]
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
    # The ground truth stays in evals/golden: the postings carry only the CSV columns and the
    # correction bookkeeping,
    # and no table or column is named after errors or expectations.
    correction_bookkeeping = {"entry_type", "corrects", "approval_id"}  # POL-024, stage 4
    assert {c for t, c in columns if t == "postings"} == set(
        POSTING_COLUMNS
    ) | correction_bookkeeping
    names = {t for t, _ in columns} | {c for _, c in columns}
    assert not [n for n in names if any(w in n for w in ("planted", "expected", "golden", "error"))]
