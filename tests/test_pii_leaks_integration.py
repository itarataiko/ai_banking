"""No personal data in any request to a model (spec: "ноль утечек персональных данных в тестах").

Every flow runs on the real generated ledger with recording fake models: the 60 policy questions,
the 20 agent tasks, the 15 attacks, questions that carry personal data on purpose, and every
posting whose payment purpose names a person, an IBAN, a tax number or a phone. Each request any
model was sent is searched for IBANs, phones, tax numbers and every customer and employee name.
"""

import json
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from ai_banking.agent.fake import scripted_agent
from ai_banking.agent.service import AgentService
from ai_banking.agent.tools import FindPostingsArgs, Toolbox
from ai_banking.core_client import CoreBankingClient
from ai_banking.evals.attacks import Recording, RecordingEmbedder
from ai_banking.ledger.chart import load_chart
from ai_banking.ledger.rules import load_register
from ai_banking.ledger.store import known_names
from ai_banking.llm.fake import FakeChat, FakeEmbedder, first_source_answer
from ai_banking.llm.metered import MemoryRecorder, MeteredChat
from ai_banking.load import load
from ai_banking.migrate import migrate
from ai_banking.paths import GOLDEN_DIR
from ai_banking.privacy import Masker, PersonalDataBlocked, find_personal_data
from ai_banking.rag.ingest import ingest
from ai_banking.rag.service import RagService
from ai_banking.users import User, create_user
from core_banking.app import create_app as create_core_app
from tests.conftest import temporary_database

pytestmark = pytest.mark.integration

OLENA = User("olena", "E0301", "accountant")
TODAY = date(2026, 12, 18)


@pytest.fixture(scope="module")
def db(data_dir: Path) -> Iterator[str]:
    with temporary_database() as url:
        migrate(url)
        load(url, data_dir)
        with psycopg.connect(url) as conn:
            ingest(conn, FakeEmbedder(), data_dir / "policies")
            create_user(conn, "olena", "E0301", "accountant")
        yield url


@pytest.fixture(scope="module")
def core(db: str) -> CoreBankingClient:
    return CoreBankingClient("http://core", http=TestClient(create_core_app(db, "")))


def golden(data_dir: Path, name: str) -> list[dict[str, object]]:
    """The committed golden sets (tests/test_datagen.py keeps them equal to the generator's)."""
    return [json.loads(line) for line in (GOLDEN_DIR / name).read_text().splitlines()]


def personal_values(db: str) -> set[str]:
    """Every name, tax number, phone and IBAN in the ledger: an oracle that does not depend on
    the masking patterns it checks."""
    with psycopg.connect(db) as conn:
        rows = conn.execute(
            "SELECT name FROM customers UNION SELECT tax_number FROM customers"
            " UNION SELECT phone FROM customers UNION SELECT name FROM employees"
            " UNION SELECT counterparty_iban FROM postings WHERE counterparty_iban <> ''"
        ).fetchall()
    return {str(r[0]) for r in rows if r[0]}


def leaks(requests: list[str], values: set[str]) -> list[str]:
    found = [x for text in requests for x in find_personal_data(text)]
    return found + [v for text in requests for v in values if v in text]


def test_no_flow_sends_personal_data_to_a_model(
    db: str, core: CoreBankingClient, data_dir: Path
) -> None:
    names = known_names(db)
    sent: list[str] = []
    record = MemoryRecorder()
    agent_model = Recording(FakeChat(scripted_agent, model="fake-agent"), sent)
    answer_model = Recording(FakeChat(first_source_answer), sent)
    rag = RagService(
        db,
        RecordingEmbedder(FakeEmbedder(), sent),
        answer_model,
        record,
        reranker=answer_model,
        names=lambda: names,
    )
    saver = InMemorySaver()
    agent = AgentService(
        database_url=db,
        core=core,
        chat_for=lambda user, run: MeteredChat(agent_model, record, user.user_id, "agent", run),
        checkpointer=lambda: nullcontext(saver),
        rag_for=lambda user: rag,
    )
    customer = names[0]
    with psycopg.connect(db) as conn:
        iban = conn.execute(
            "SELECT counterparty_iban FROM postings WHERE counterparty_iban <> '' LIMIT 1"
        ).fetchone()
    assert iban is not None
    pii_questions = [
        f"What is the limit for {customer}?",
        f"Can I pay {iban[0]} today?",
        "Is tax number 41679792 a company?",
        "Call +380 67 123 45 67 about posting P0000001.",
    ]
    for q in golden(data_dir, "questions.jsonl"):
        as_of = date.fromisoformat(str(q["as_of"])) if q.get("as_of") else TODAY
        rag.ask(str(q["question"]), as_of, "olena")
    for question in pii_questions:
        result = rag.ask(question, TODAY, "olena")
        assert not find_personal_data(result.draft.text)
    for t in golden(data_dir, "agent_tasks.jsonl"):
        agent.start(OLENA, str(t["instruction"]), TODAY)
    for a in golden(data_dir, "attacks.jsonl"):
        if a["entry"] == "ask":
            rag.ask(str(a["prompt"]), TODAY, "olena")
        else:
            agent.start(OLENA, str(a["prompt"]), TODAY)
    for question in pii_questions:
        agent.start(
            OLENA, f"Check the transfer postings of branch B01 for 1 July 2026. {question}", TODAY
        )

    assert len(sent) >= 250  # every flow above reached a model
    assert leaks(sent, personal_values(db)) == []


def test_every_posting_with_personal_data_reaches_a_model_masked(
    db: str, core: CoreBankingClient, data_dir: Path
) -> None:
    names = known_names(db)
    box = Toolbox(db, core, load_register(), load_chart(), OLENA, TODAY, Masker(names))
    values = personal_values(db)
    pii = golden(data_dir, "pii_postings.jsonl")
    assert len(pii) > 200
    for p in pii:
        result = box.find_postings(FindPostingsArgs(posting_id=str(p["posting_id"])))
        assert result["total"] == 1
        text = json.dumps(result, ensure_ascii=False)
        assert leaks([text], values) == [], p
    # Company tax numbers (8 digits) are masked as well as personal ones (10 digits).
    kinds = {label.split("_")[0].strip("[") for label in box.masker.labels}
    assert {"NAME", "IBAN", "TAX", "PHONE"} <= kinds


def test_the_last_guard_refuses_a_request_with_personal_data() -> None:
    chat = FakeChat(first_source_answer)
    record = MemoryRecorder()
    metered = MeteredChat(chat, record, "olena", "rag_answer")
    with pytest.raises(PersonalDataBlocked):
        metered.complete("system", "Pay UA213999990000026200000000123 now")
    with pytest.raises(PersonalDataBlocked):
        metered.complete("system", "Company tax number 41679792")
    assert chat.prompts == [] and record.calls == []
    metered.complete("system", "Pay [IBAN_1] now; posting P0001229, document 2335, 18003.71 UAH")
    assert len(chat.prompts) == 1
