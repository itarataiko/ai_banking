"""Database access. Stage 1 only needs a liveness check; the pool arrives with real queries."""

from dataclasses import dataclass

import psycopg


@dataclass(frozen=True)
class DbStatus:
    reachable: bool
    # None when the database answers but the `vector` extension is not installed.
    pgvector_version: str | None


async def check_database(database_url: str, connect_timeout_s: int) -> DbStatus:
    """Connects once and reads the installed pgvector version. Never raises."""
    try:
        async with await psycopg.AsyncConnection.connect(
            database_url, connect_timeout=connect_timeout_s
        ) as conn:
            cur = await conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            row = await cur.fetchone()
    except psycopg.Error:
        return DbStatus(reachable=False, pgvector_version=None)
    return DbStatus(reachable=True, pgvector_version=str(row[0]) if row else None)
