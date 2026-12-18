"""Shared fixtures. Database fixtures skip unless TEST_DATABASE_URL is set."""

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from ai_banking.datagen.build import build

ADMIN_URL = os.environ.get("TEST_DATABASE_URL")


@contextmanager
def temporary_database() -> Iterator[str]:
    """An empty database of its own, dropped afterwards."""
    if not ADMIN_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    name = f"ai_banking_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield make_conninfo(ADMIN_URL, dbname=name)
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def fresh_db() -> Iterator[str]:
    with temporary_database() as url:
        yield url


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The generated data, built once per test session."""
    root = tmp_path_factory.mktemp("data")
    build(42, root / "out", root / "golden")
    return root / "out"
