"""/health without a database: the checker is replaced by fakes."""

import pytest
from fastapi.testclient import TestClient

from ai_banking.db import DbStatus
from ai_banking.health import DbChecker, get_db_checker
from ai_banking.main import create_app


def client_with(db: DbStatus) -> TestClient:
    app = create_app()

    async def fake() -> DbStatus:
        return db

    def provide() -> DbChecker:
        return fake

    app.dependency_overrides[get_db_checker] = provide
    return TestClient(app)


def test_health_ok_when_database_and_pgvector_are_there() -> None:
    res = client_with(DbStatus(reachable=True, pgvector_version="0.8.0")).get("/health")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["pgvector"] == "0.8.0"
    assert body["version"]


@pytest.mark.parametrize(
    ("db", "database"),
    [
        (DbStatus(reachable=False, pgvector_version=None), "unavailable"),
        (DbStatus(reachable=True, pgvector_version=None), "ok"),
    ],
    ids=["database-down", "pgvector-missing"],
)
def test_health_degraded_answers_503(db: DbStatus, database: str) -> None:
    res = client_with(db).get("/health")

    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "degraded"
    assert body["database"] == database
    assert body["pgvector"] is None
