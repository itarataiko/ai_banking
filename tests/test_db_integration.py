"""Against a real PostgreSQL with pgvector. Skipped unless TEST_DATABASE_URL is set (CI sets it)."""

import os

import pytest
from fastapi.testclient import TestClient

from ai_banking.config import get_settings
from ai_banking.db import check_database
from ai_banking.main import create_app

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


async def test_check_database_reads_pgvector_version() -> None:
    assert DATABASE_URL
    status = await check_database(DATABASE_URL, connect_timeout_s=2)

    assert status.reachable
    assert status.pgvector_version


async def test_check_database_reports_unreachable_without_raising() -> None:
    # Port 1 on localhost: nothing listens there, so the connection is refused at once.
    status = await check_database("postgresql://nobody@127.0.0.1:1/none", connect_timeout_s=2)

    assert not status.reachable
    assert status.pgvector_version is None


def test_health_endpoint_against_real_database(monkeypatch: pytest.MonkeyPatch) -> None:
    assert DATABASE_URL
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    get_settings.cache_clear()
    try:
        res = TestClient(create_app()).get("/health")
    finally:
        get_settings.cache_clear()

    assert res.status_code == 200
    assert res.json()["status"] == "ok"
