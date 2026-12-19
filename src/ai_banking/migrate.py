"""A small migration runner: applies db/migrations/NNNN_name.sql in order, once each.

Why our own: the schema is plain SQL, and we need exactly three things — order, "applied once",
and a refusal to run when an applied migration has been edited (CLAUDE.md, non-negotiable 7).

    python -m ai_banking.migrate            # uses DATABASE_URL
"""

import argparse
import hashlib
import re
from pathlib import Path

import psycopg

from ai_banking.config import get_settings
from ai_banking.paths import MIGRATIONS_DIR

NAME = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
LOCK_ID = 7_406_330_101  # any constant; serialises concurrent runners

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    text PRIMARY KEY,
    checksum   text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


class MigrationError(RuntimeError):
    pass


def migration_files(directory: Path) -> list[Path]:
    files = sorted(directory.glob("*.sql"))
    for f in files:
        if not NAME.match(f.name):
            raise MigrationError(f"{f.name}: expected NNNN_lowercase_name.sql")
    numbers = [f.name[:4] for f in files]
    if len(set(numbers)) != len(numbers):
        raise MigrationError("two migrations share a number")
    return files


def migrate(database_url: str, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Applies pending migrations, each in its own transaction. Returns the versions applied."""
    files = migration_files(directory)
    applied_now: list[str] = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
        try:
            conn.execute(CREATE_TABLE)
            rows = conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
            applied = {str(v): str(c) for v, c in rows}
            known = {f.stem for f in files}
            missing = sorted(set(applied) - known)
            if missing:
                raise MigrationError(f"applied migrations are missing from disk: {missing}")
            for f in files:
                sql = f.read_bytes()
                checksum = hashlib.sha256(sql).hexdigest()
                if f.stem in applied:
                    if applied[f.stem] != checksum:
                        raise MigrationError(
                            f"{f.name} was edited after it was applied; add a new migration"
                        )
                    continue
                with conn.transaction():
                    conn.execute(sql)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                        (f.stem, checksum),
                    )
                applied_now.append(f.stem)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
    return applied_now


def setup_checkpoints(database_url: str) -> None:
    """LangGraph keeps paused agent runs in its own tables, created by its own idempotent setup."""
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(database_url) as saver:
        saver.setup()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Apply pending database migrations.")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)
    url = args.database_url or get_settings().database_url
    applied = migrate(url)
    print("applied: " + (", ".join(applied) if applied else "nothing, already up to date"))
    setup_checkpoints(url)
    print("LangGraph checkpoint tables: ready")


if __name__ == "__main__":
    main()
