"""Ingestion, hybrid search, /ask and the eval runner against a real PostgreSQL with pgvector.

The embedder and the models are fakes: these tests check the plumbing, not answer quality.
"""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from ai_banking.auth import current_user
from ai_banking.db import database_url
from ai_banking.evals.rag import RunAborted, load_questions, preflight, run, select, write_report
from ai_banking.llm.base import LLMError
from ai_banking.llm.fake import FakeChat, FakeEmbedder, first_source_answer, lenient_judge
from ai_banking.llm.metered import MemoryRecorder, db_recorder
from ai_banking.load import load
from ai_banking.main import create_app
from ai_banking.migrate import migrate
from ai_banking.rag.api import _service
from ai_banking.rag.ingest import ingest
from ai_banking.rag.retrieve import IndexMismatchError, search
from ai_banking.rag.service import RagService
from ai_banking.users import User
from tests.conftest import temporary_database

pytestmark = pytest.mark.integration

IBAN = "UA213999990000026200000000123"


@pytest.fixture(scope="module")
def indexed_db(data_dir: Path) -> Iterator[str]:
    with temporary_database() as url:
        migrate(url)
        load(url, data_dir)
        with psycopg.connect(url) as conn:
            result = ingest(conn, FakeEmbedder(), data_dir / "policies")
        assert result.chunks == 204 and result.chunking == "1/0"
        yield url


def service(url: str, record: object = None, chat: FakeChat | None = None) -> RagService:
    return RagService(
        database_url=url,
        embedder=FakeEmbedder(),
        chat=chat or FakeChat(first_source_answer),
        record=record or MemoryRecorder(),  # type: ignore[arg-type]
        reranker=FakeChat(first_source_answer),
    )


def sections(url: str, question: str, as_of: date) -> list[tuple[str, int, str]]:
    with psycopg.connect(url) as conn:
        hits = search(conn, FakeEmbedder(), question, as_of, candidates=20)
    return [(h.doc_id, h.version, s) for h in hits for s in h.sections]


def test_only_the_version_in_force_on_the_date_is_searched(indexed_db: str) -> None:
    q = "Does a cash withdrawal by an individual above the limit need the cash supervisor?"
    before = sections(indexed_db, q, date(2026, 5, 11))
    after = sections(indexed_db, q, date(2026, 8, 10))
    assert ("POL-005", 1, "4.1") in before
    assert all((d, v) != ("POL-005", 2) for d, v, _ in before)
    assert ("POL-005", 2, "4.1") in after
    assert all((d, v) != ("POL-005", 1) for d, v, _ in after)


def test_full_text_search_finds_an_account_number(indexed_db: str) -> None:
    found = sections(indexed_db, "3902", date(2026, 12, 18))
    assert ("POL-010", 1, "2.3") in found[:5]


def test_an_index_built_with_another_embedder_is_refused(indexed_db: str) -> None:
    class Other(FakeEmbedder):
        model = "fake-other"

    with psycopg.connect(indexed_db) as conn, pytest.raises(IndexMismatchError):
        search(conn, Other(), "cash", date(2026, 12, 18))


def test_ask_returns_cited_answer_masks_pii_and_meters_the_user(indexed_db: str) -> None:
    chat = FakeChat(first_source_answer)
    svc = service(indexed_db, db_recorder(indexed_db), chat)
    app = create_app()
    app.dependency_overrides[_service] = lambda: svc
    app.dependency_overrides[database_url] = lambda: indexed_db
    app.dependency_overrides[current_user] = lambda: User("olena", "E0301", "accountant")
    client = TestClient(app)

    r = client.post("/ask", json={"question": "How is a cash deposit to a card account recorded?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert not body["refused"] and body["citations"][0]["doc_id"].startswith("POL-")
    assert "[POL-" in body["answer"]

    r = client.post(
        "/ask", json={"question": f"Can I send money to {IBAN}?", "as_of": "2026-08-10"}
    )
    assert r.status_code == 200
    assert all(IBAN not in system + user for system, user in chat.prompts)

    with psycopg.connect(indexed_db) as conn:
        purposes = conn.execute(
            "SELECT purpose, count(*) FROM model_calls WHERE user_id = 'olena' GROUP BY 1"
        ).fetchall()
    assert dict(purposes) == {"rag_search": 2, "rag_rerank": 2, "rag_answer": 2}


def test_ask_needs_a_valid_token(indexed_db: str) -> None:
    app = create_app()
    app.dependency_overrides[_service] = lambda: service(indexed_db)
    client = TestClient(app)
    assert client.post("/ask", json={"question": "Anything?"}).status_code == 401


def test_eval_runner_writes_a_report_for_baseline_and_rag(indexed_db: str, tmp_path: Path) -> None:
    questions = select(load_questions(), 12)
    judge = FakeChat(lenient_judge, model="fake-judge")
    results = run(
        ["baseline", "rag"],
        questions,
        service(indexed_db),
        judge,
        run_id="test",
        workers=2,
        progress=lambda _: None,
    )
    baseline, rag = results["baseline"][1], results["rag"][1]
    assert baseline["errors"] == 0 and rag["errors"] == 0
    assert baseline["honest_refusal"] == 1.0 and baseline.get("recall_at_5") is None
    assert 0 <= rag["recall_at_5"] <= 1 and rag["groundedness"] == 1.0
    report = write_report(tmp_path / "run", {"run_id": "test"}, results)
    text = report.read_text()
    assert "| Recall@5 (after reranking) | >= 0.90" in text and "Baseline" in text
    assert (tmp_path / "run" / "results-rag.jsonl").exists()
    assert json.loads((tmp_path / "run" / "summary.json").read_text())["summaries"]["rag"]


def no_credit(system: str, user: str) -> str:
    raise LLMError("Anthropic call failed: BadRequestError: 400 Your credit balance is too low")


def test_a_dead_provider_stops_the_run_early(indexed_db: str) -> None:
    with pytest.raises(LLMError, match="credit balance"):
        preflight([FakeChat(no_credit)])
    broken = FakeChat(no_credit)
    with pytest.raises(RunAborted, match="credit balance"):
        run(
            ["rag"],
            load_questions(),
            service(indexed_db, chat=broken),
            None,
            run_id="test",
            workers=2,
            progress=lambda _: None,
        )
    assert len(broken.prompts) < 20  # stopped long before all 60 questions
