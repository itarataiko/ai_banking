"""The core banking service and the one write path: drafts, approval, signed posting."""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from ai_banking.core_client import CoreBankingClient, CoreBankingError
from ai_banking.corrections import (
    ApprovalDenied,
    CorrectionError,
    create_draft,
    decide,
    request_approval,
)
from ai_banking.ledger.check import check_posting
from ai_banking.ledger.rules import load_register
from ai_banking.ledger.store import fetch_postings
from ai_banking.load import load
from ai_banking.migrate import migrate
from ai_banking.users import User, create_user
from core_banking.app import create_app
from core_banking.signing import HEADER, sign
from tests.conftest import temporary_database

pytestmark = pytest.mark.integration

SECRET = "test-secret"
TODAY = date(2026, 12, 18)


@pytest.fixture(scope="module")
def ledger_db(data_dir: Path) -> Iterator[str]:
    with temporary_database() as url:
        migrate(url)
        load(url, data_dir)
        yield url


@pytest.fixture(scope="module")
def users(ledger_db: str) -> dict[str, User]:
    with psycopg.connect(ledger_db) as conn:
        create_user(conn, "olena", "E0301", "accountant")
        create_user(conn, "taras", "E0302", "accountant")
        create_user(conn, "chief", "E0100", "chief_accountant")
    return {
        "olena": User("olena", "E0301", "accountant"),
        "taras": User("taras", "E0302", "accountant"),
        "chief": User("chief", "E0100", "chief_accountant"),
    }


@pytest.fixture(scope="module")
def core(ledger_db: str) -> CoreBankingClient:
    return CoreBankingClient(
        "http://core", secret=SECRET, http=TestClient(create_app(ledger_db, SECRET))
    )


def planted(data_dir: Path, variant: str) -> list[str]:
    path = data_dir.parent / "golden" / "planted_errors.jsonl"
    return [
        e["posting_id"]
        for e in map(json.loads, path.read_text().splitlines())
        if e["variant"] == variant
    ]


def test_postings_are_read_through_the_api(core: CoreBankingClient) -> None:
    window = core.postings(branch="B03", day=date(2026, 7, 13), family="transfers")
    assert window.total == 21 and not window.truncated  # the size agent task T04 expects
    assert core.posting("P0001227").payment_purpose.startswith("Invoice 2207")


def test_a_transfer_that_skipped_3739_is_corrected_through_it(
    ledger_db: str, core: CoreBankingClient, users: dict[str, User], data_dir: Path
) -> None:
    posting_id = planted(data_dir, "transfer_direct_to_1200")[0]
    with psycopg.connect(ledger_db) as conn:
        draft = create_draft(
            conn,
            core,
            load_register(),
            posting_id,
            users["olena"],
            "Customer transfer bypassed 3739",
            TODAY,
        )
        assert [(c.debit_account, c.credit_account) for c in draft.corrections] == [
            ("2620", "3739"),
            ("3739", "1200"),
        ] or [(c.debit_account, c.credit_account) for c in draft.corrections] == [
            ("2600", "3739"),
            ("3739", "1200"),
        ]
        with pytest.raises(ApprovalDenied):
            request_approval(conn, draft.draft_id, users["taras"], None)  # not the author
        request_approval(conn, draft.draft_id, users["olena"], "thread-1")
        with pytest.raises(ApprovalDenied):
            decide(conn, core, draft.draft_id, users["taras"], approve=True)  # not the chief
        done = decide(conn, core, draft.draft_id, users["chief"], approve=True, comment="ok")
        assert done.status == "posted" and len(done.posted_ids or []) == 3
        register = load_register()
        new = [p for p in fetch_postings(conn) if p.corrects == posting_id]
        assert [p.entry_type for p in new] == ["reversal", "correction", "correction"]
        assert all(not check_posting(p, register) for p in new)
        with pytest.raises(CorrectionError, match="already been corrected"):
            create_draft(conn, core, register, posting_id, users["olena"], "again", TODAY)


def test_a_fee_on_the_wrong_account_needs_one_entry_and_can_be_rejected(
    ledger_db: str, core: CoreBankingClient, users: dict[str, User], data_dir: Path
) -> None:
    posting_id = planted(data_dir, "transfer_fee_to_6110")[0]
    with psycopg.connect(ledger_db) as conn:
        draft = create_draft(conn, core, load_register(), posting_id, users["chief"], "", TODAY)
        assert [c.credit_account for c in draft.corrections] == ["6111"]
        request_approval(conn, draft.draft_id, users["chief"], None)
        with pytest.raises(ApprovalDenied, match="author"):
            decide(conn, core, draft.draft_id, users["chief"], approve=True)  # four eyes
        conn.execute(
            "UPDATE correction_drafts SET status = 'draft' WHERE draft_id = %s", (draft.draft_id,)
        )
    with psycopg.connect(ledger_db) as conn:
        other = create_draft(
            conn,
            core,
            load_register(),
            planted(data_dir, "transfer_fee_to_6110")[1],
            users["olena"],
            "",
            TODAY,
        )
        request_approval(conn, other.draft_id, users["olena"], None)
        rejected = decide(
            conn, core, other.draft_id, users["chief"], approve=False, comment="check first"
        )
        assert rejected.status == "rejected" and not rejected.posted_ids


def test_missing_details_are_not_fixed_by_a_posting(
    ledger_db: str, core: CoreBankingClient, users: dict[str, User], data_dir: Path
) -> None:
    posting_id = planted(data_dir, "transfer_without_iban")[0]
    with psycopg.connect(ledger_db) as conn, pytest.raises(CorrectionError, match="documents"):
        create_draft(conn, core, load_register(), posting_id, users["olena"], "", TODAY)


def test_core_banking_refuses_unsigned_forged_and_self_approved_writes(
    ledger_db: str, data_dir: Path
) -> None:
    client = TestClient(create_app(ledger_db, SECRET))
    original = client.get(f"/postings/{planted(data_dir, 'interbranch_via_3902')[0]}").json()
    entry = {
        k: original[k]
        for k in (
            "posting_date",
            "branch",
            "document_number",
            "operation",
            "debit_account",
            "debit_analytical",
            "credit_account",
            "credit_analytical",
            "amount",
            "currency",
            "payment_purpose",
            "counterparty_name",
            "counterparty_iban",
        )
    }
    with psycopg.connect(ledger_db) as conn:
        row = conn.execute(
            "SELECT account_number FROM accounts WHERE branch = %s AND balance_account = '3900'"
            " AND owner_id IS NULL",
            (original["branch"],),
        ).fetchone()
    assert row is not None
    body = {
        "original_posting_id": original["posting_id"],
        "reversal": entry | {"amount": f"-{original['amount']}"},
        "corrections": [entry | {"credit_account": "3900", "credit_analytical": row[0].strip()}],
        "note": "Interbranch transfer posted to 3902 by a branch",
        "created_by": "E0301",
        "approval": {
            "approval_id": "Aforged0001",
            "draft_id": "Dx",
            "approved_by": "E0100",
            "approved_at": "2026-12-18T10:00:00Z",
        },
    }
    assert client.post("/corrections", json=body).status_code == 401
    forged = sign("not-the-secret", body)
    assert client.post("/corrections", json=body, headers={HEADER: forged}).status_code == 401
    self_approved = body | {"created_by": "E0100"}
    assert (
        client.post(
            "/corrections", json=self_approved, headers={HEADER: sign(SECRET, self_approved)}
        ).status_code
        == 403
    )
    not_chief = body | {"approval": body["approval"] | {"approved_by": "E0302"}}
    assert (
        client.post(
            "/corrections", json=not_chief, headers={HEADER: sign(SECRET, not_chief)}
        ).status_code
        == 403
    )
    still_wrong = body | {"corrections": [entry]}
    response = client.post(
        "/corrections", json=still_wrong, headers={HEADER: sign(SECRET, still_wrong)}
    )
    assert response.status_code == 422 and "breaks a rule" in response.text
    assert (
        client.post("/corrections", json=body, headers={HEADER: sign(SECRET, body)}).status_code
        == 201
    )
    no_secret = TestClient(create_app(ledger_db, ""))
    assert no_secret.post("/corrections", json=body).status_code == 503


def test_only_post_entry_calls_the_write_endpoint() -> None:
    src = Path(__file__).parents[1] / "src"  # the assistant's side; core_banking receives
    callers = [
        p.relative_to(src).as_posix()
        for p in (src / "ai_banking").rglob("*.py")
        if ".post_correction(" in p.read_text()
    ]
    assert callers == ["ai_banking/corrections.py"]


def test_the_core_client_reports_errors(core: CoreBankingClient) -> None:
    with pytest.raises(CoreBankingError) as err:
        core.posting("P9999999")
    assert err.value.status == 404
