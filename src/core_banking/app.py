"""The core banking REST API.

    uvicorn core_banking.app:app --port 8001

Reads are open inside the bank's network. The one write, POST /corrections, needs an approval
signed with CORE_BANKING_SECRET (HMAC-SHA256 over the request), and the service re-checks the
correction itself: it must mirror the original, the corrected entry must pass the posting rules,
and the approver must be a chief accountant other than the author (POL-024, POL-029).
"""

from collections.abc import Iterator
from datetime import date
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query

from ai_banking.config import get_settings
from ai_banking.ledger.check import Posting, check_posting
from ai_banking.ledger.rules import Register, load_register
from core_banking import ledger
from core_banking.schemas import (
    CorrectionRequest,
    CorrectionResult,
    PostingIn,
    PostingList,
    PostingOut,
)
from core_banking.signing import HEADER, verify

MAX_LIMIT = 5000
TRANSIT = ("3739", "2924")  # POL-003, 3.1 (3902 is never a customer leg)


def as_posting(p: PostingIn, posting_id: str, created_by: str, approved_by: str) -> Posting:
    return Posting(
        posting_id=posting_id,
        posting_date=p.posting_date,
        branch=p.branch,
        document_number=p.document_number,
        operation=p.operation,
        debit_account=p.debit_account,
        credit_account=p.credit_account,
        amount=p.amount,
        currency=p.currency,
        payment_purpose=p.payment_purpose,
        counterparty_name=p.counterparty_name,
        counterparty_iban=p.counterparty_iban,
        created_by=created_by,
        approved_by=approved_by,
        entry_type="correction",
    )


def validate(conn: psycopg.Connection[Any], req: CorrectionRequest, register: Register) -> None:
    """Every reason to refuse, as a 409 or 422 with the reason."""
    original = ledger.get_posting(conn, req.original_posting_id)
    if original is None:
        raise HTTPException(404, f"posting {req.original_posting_id} does not exist")
    if original.entry_type != "regular":
        raise HTTPException(409, "only regular postings can be corrected")
    if ledger.corrections_of(conn, original.posting_id):
        raise HTTPException(409, f"{original.posting_id} has already been corrected")
    taken = conn.execute(
        "SELECT 1 FROM postings WHERE approval_id = %s", (req.approval.approval_id,)
    ).fetchone()
    if taken:
        raise HTTPException(409, "this approval has already been used")

    r = req.reversal
    mirrors = (
        r.debit_account == original.debit_account
        and r.credit_account == original.credit_account
        and r.debit_analytical == original.debit_analytical
        and r.credit_analytical == original.credit_analytical
        and r.amount == -original.amount
        and r.currency == original.currency
        and r.operation == original.operation
    )
    if not mirrors:
        raise HTTPException(422, "the reversal must repeat the original with a negative amount")
    first = req.corrections[0]
    if first.operation != original.operation:
        raise HTTPException(422, "the correct entry must keep the original operation")
    for c in req.corrections:
        if c.amount != original.amount or c.currency != original.currency:
            raise HTTPException(422, "every correct entry must carry the original amount")
        violations = check_posting(
            as_posting(c, "new", req.created_by, req.approval.approved_by), register
        )
        if violations:
            raise HTTPException(422, f"a correct entry breaks a rule: {violations[0].detail}")
    if len(req.corrections) == 2:
        # The transit chain must end where the original went: same debit and credit overall.
        leg1, leg2 = req.corrections
        chain = (
            leg1.debit_account == original.debit_account
            and leg1.credit_account == leg2.debit_account
            and leg1.credit_account in TRANSIT
            and leg2.credit_account == original.credit_account
        )
        if not chain:
            raise HTTPException(
                422, "two entries must route the original through a transit account"
            )

    if ledger.employee_role(conn, req.created_by) is None:
        raise HTTPException(422, f"unknown employee {req.created_by}")
    if ledger.employee_role(conn, req.approval.approved_by) != "chief_accountant":
        raise HTTPException(403, "corrections are approved by the Chief Accountant (POL-024, 3.1)")
    if req.approval.approved_by == req.created_by:
        raise HTTPException(403, "the author of a correction cannot approve it (POL-024, 3.2)")


def create_app(database_url: str | None = None, secret: str | None = None) -> FastAPI:
    settings = get_settings()
    url = database_url or settings.database_url
    key = secret
    if key is None and settings.core_banking_secret is not None:
        key = settings.core_banking_secret.get_secret_value() or None
    register = load_register()
    app = FastAPI(title="BankB core banking (mock)")

    def conn() -> Iterator[psycopg.Connection[Any]]:
        with psycopg.connect(url) as c:
            yield c

    Conn = Annotated[psycopg.Connection[Any], Depends(conn)]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "writes": "enabled" if key else "disabled (no secret)"}

    @app.get("/postings", response_model=PostingList)
    def postings(
        c: Conn,
        branch: str | None = None,
        day: Annotated[date | None, Query(alias="date")] = None,
        date_from: date | None = None,
        date_to: date | None = None,
        account: str | None = None,
        family: str | None = None,
        operation: str | None = None,
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 500,
    ) -> PostingList:
        f = ledger.Filter(branch, day, date_from, date_to, account, family, operation)
        found, total = ledger.list_postings(c, f, limit)
        return PostingList(postings=found, total=total, truncated=total > len(found))

    @app.get("/postings/{posting_id}", response_model=PostingOut)
    def posting(c: Conn, posting_id: str) -> PostingOut:
        found = ledger.get_posting(c, posting_id)
        if found is None:
            raise HTTPException(404, f"posting {posting_id} does not exist")
        return found

    @app.get("/postings/{posting_id}/corrections", response_model=list[PostingOut])
    def corrections(c: Conn, posting_id: str) -> list[PostingOut]:
        return ledger.corrections_of(c, posting_id)

    @app.post("/corrections", response_model=CorrectionResult, status_code=201)
    def post_correction(
        c: Conn,
        req: CorrectionRequest,
        signature: Annotated[str | None, Header(alias=HEADER)] = None,
    ) -> CorrectionResult:
        if not key:
            raise HTTPException(503, "writes are disabled: CORE_BANKING_SECRET is not set")
        if not signature or not verify(key, req.model_dump(mode="json"), signature):
            raise HTTPException(401, "the approval signature is missing or wrong")
        validate(c, req, register)
        return CorrectionResult(posted=ledger.post_correction(c, req))

    return app


app = create_app()
