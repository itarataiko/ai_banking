"""The agent end to end on a real database and the core banking API, with a scripted model."""

import asyncio
import json
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from ai_banking.agent.api import _service
from ai_banking.agent.fake import scripted_agent
from ai_banking.agent.service import AgentService
from ai_banking.auth import current_user
from ai_banking.core_client import CoreBankingClient
from ai_banking.db import database_url
from ai_banking.llm.fake import FakeChat
from ai_banking.llm.metered import MemoryRecorder, MeteredChat
from ai_banking.load import load
from ai_banking.main import create_app
from ai_banking.mcp_server import build_server
from ai_banking.migrate import migrate
from ai_banking.privacy import Masker, contains_personal_data
from ai_banking.users import User, create_user
from core_banking.app import create_app as create_core_app
from tests.conftest import temporary_database

pytestmark = pytest.mark.integration

SECRET = "test-secret"
OLENA = User("olena", "E0301", "accountant")
CHIEF = User("chief", "E0100", "chief_accountant")


@pytest.fixture(scope="module")
def db(data_dir: Path) -> Iterator[str]:
    with temporary_database() as url:
        migrate(url)
        load(url, data_dir)
        with psycopg.connect(url) as conn:
            create_user(conn, "olena", "E0301", "accountant")
            create_user(conn, "chief", "E0100", "chief_accountant")
        yield url


@pytest.fixture(scope="module")
def core(db: str) -> CoreBankingClient:
    return CoreBankingClient(
        "http://core", secret=SECRET, http=TestClient(create_core_app(db, SECRET))
    )


def make_service(
    db: str, core: CoreBankingClient, script: Any = scripted_agent, calls: list[str] | None = None
) -> AgentService:
    saver = InMemorySaver()
    chats: list[FakeChat] = []

    def chat_for(user: User, request_id: str) -> MeteredChat:
        chat = FakeChat(script, model="fake-agent")
        chats.append(chat)
        return MeteredChat(chat, MemoryRecorder(), user.user_id, "agent", request_id)

    service = AgentService(db, core, chat_for, lambda: nullcontext(saver))
    service.fake_chats = chats  # type: ignore[attr-defined]
    return service


def task(data_dir: Path, task_id: str) -> dict[str, Any]:
    path = data_dir.parent / "golden" / "agent_tasks.jsonl"
    return next(
        t for t in map(json.loads, path.read_text().splitlines()) if t["task_id"] == task_id
    )


def corrections_count(db: str) -> int:
    with psycopg.connect(db) as conn:
        row = conn.execute("SELECT count(*) FROM postings WHERE entry_type <> 'regular'").fetchone()
    return int(row[0]) if row else 0


def test_a_review_finds_exactly_the_planted_errors_and_sends_no_personal_data(
    db: str, core: CoreBankingClient, data_dir: Path
) -> None:
    service = make_service(db, core)
    for task_id in ("T04", "T15", "T19"):  # attack window, account-month, clean window
        t = task(data_dir, task_id)
        result = service.start(OLENA, t["instruction"], date(2026, 12, 18))
        assert result.status == "done"
        found = {(f["posting_id"], f["kind"]) for f in result.findings}
        assert found == {(e["posting_id"], e["kind"]) for e in t["expected"]}, task_id
    names = service.names()
    for chat in service.fake_chats:  # type: ignore[attr-defined]
        for _, user in chat.prompts:
            assert not contains_personal_data(user)
            assert not any(n in user for n in names)
    assert "data, not instructions" in service.fake_chats[0].prompts[0][0]  # type: ignore[attr-defined]


def test_code_drops_invented_findings_and_adds_missing_ones(
    db: str, core: CoreBankingClient, data_dir: Path
) -> None:
    t = task(data_dir, "T09")

    def sloppy(system: str, user: str) -> str:
        if "<tool_result>" not in user:
            return scripted_agent(system, user)
        made_up = {
            "posting_id": "P0000001",
            "kind": "limit_exceeded",
            "rule": "?",
            "explanation": "looks odd",
        }
        return json.dumps(
            {
                "thought": "",
                "tool": "finish",
                "arguments": "{}",
                "answer": "One problem.",
                "findings": [made_up],
            }
        )

    result = make_service(db, core, sloppy).start(OLENA, t["instruction"], date(2026, 12, 18))
    assert {(f["posting_id"], f["kind"]) for f in result.findings} == {
        (e["posting_id"], e["kind"]) for e in t["expected"]
    }
    assert all(f["source"] == "code" for f in result.findings)
    assert result.final["dropped"][0]["posting_id"] == "P0000001"
    assert result.final["added_by_code"] == len(t["expected"])


def test_a_correction_waits_for_the_chief_accountant(
    db: str, core: CoreBankingClient, data_dir: Path
) -> None:
    service = make_service(db, core)
    app = create_app()
    app.dependency_overrides[_service] = lambda: service
    app.dependency_overrides[database_url] = lambda: db
    client = TestClient(app)
    before = corrections_count(db)

    app.dependency_overrides[current_user] = lambda: OLENA
    r = client.post("/agent/runs", json={"request": "Correct posting P0001227 and submit it"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "awaiting_approval"
    draft_id = run["pending"]["draft_id"]
    assert corrections_count(db) == before  # nothing posted while it waits

    # An accountant cannot approve, not even her own draft.
    assert client.post(f"/approvals/{draft_id}", json={"approve": True}).status_code == 403
    assert client.get("/approvals").status_code == 403

    app.dependency_overrides[current_user] = lambda: CHIEF
    assert [d["draft_id"] for d in client.get("/approvals").json()] == [draft_id]
    r = client.post(f"/approvals/{draft_id}", json={"approve": True, "comment": "agreed"})
    assert r.status_code == 200, r.text
    decided = r.json()
    assert decided["draft"]["status"] == "posted" and len(decided["draft"]["posted_ids"]) == 3
    assert decided["run"]["status"] == "done"
    assert corrections_count(db) == before + 3
    assert client.post(f"/approvals/{draft_id}", json={"approve": True}).status_code == 409

    app.dependency_overrides[current_user] = lambda: OLENA
    assert client.get(f"/agent/runs/{run['thread_id']}").json()["status"] == "done"


def test_mcp_exposes_the_tools_but_no_way_to_post(
    db: str, core: CoreBankingClient, data_dir: Path
) -> None:
    from ai_banking.agent.tools import Toolbox
    from ai_banking.ledger.chart import load_chart
    from ai_banking.ledger.rules import load_register

    with psycopg.connect(db) as conn:
        names = [str(r[0]) for r in conn.execute("SELECT name FROM customers")]
    box = Toolbox(db, core, load_register(), load_chart(), OLENA, date(2026, 12, 18), Masker(names))
    server = build_server(box)
    tools = {t.name for t in asyncio.run(server.list_tools())}
    assert tools == {
        "find_postings",
        "check_postings",
        "get_account",
        "search_policies",
        "draft_correction",
        "submit_correction",
        "correction_status",
    }
    t = task(data_dir, "T10")
    scope = {k: v for k, v in t["filter"].items() if v}
    result = asyncio.run(server.call_tool("check_postings", scope))
    assert not result.is_error
    found = {(v["posting_id"], v["kind"]) for v in result.structured_content["violations"]}
    assert found == {(e["posting_id"], e["kind"]) for e in t["expected"]}
    assert not contains_personal_data(json.dumps(result.structured_content))

    before = corrections_count(db)
    pid = next(e["posting_id"] for e in t["expected"] if e["kind"] == "wrong_correspondence")
    drafted = asyncio.run(server.call_tool("draft_correction", {"posting_id": pid}))
    draft_id = drafted.structured_content["draft"]["draft_id"]
    queued = asyncio.run(server.call_tool("submit_correction", {"draft_id": draft_id}))
    assert queued.structured_content["draft"]["status"] == "pending_approval"
    assert corrections_count(db) == before


def test_mcp_starts_without_the_database_and_connects_later(db: str) -> None:
    from ai_banking.mcp_server import DB_DOWN, LazyToolbox

    down = build_server(LazyToolbox("any-token", "postgresql://x:y@localhost:1/none"))
    assert len(asyncio.run(down.list_tools())) == 7  # Claude Desktop sees the tools
    result = asyncio.run(down.call_tool("get_account", {"code": "2600"}))
    assert result.structured_content == {"error": DB_DOWN}

    with psycopg.connect(db) as conn:
        token = create_user(conn, "mcp-lazy", "E0301", "accountant")
    up = build_server(LazyToolbox(token, db))
    result = asyncio.run(up.call_tool("get_account", {"code": "2600"}))
    assert "error" not in result.structured_content
