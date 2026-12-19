"""Correction drafts and the one path that writes to the ledger (non-negotiable 2).

A draft is computed by code from the posting rules: a red reversal of the wrong posting and the
correct entry (two entries when the original skipped a transit account). The agent may create a
draft and ask for approval; only `decide`, called for a user with the chief accountant role,
reaches `post_entry`, the single function that calls the core banking write endpoint.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import psycopg

from ai_banking import audit
from ai_banking.core_client import CoreBankingClient, CoreBankingError
from ai_banking.ledger.check import Posting, check_posting
from ai_banking.ledger.rules import Register
from ai_banking.users import User, get_user
from core_banking.schemas import Approval, CorrectionRequest, PostingIn, PostingOut

TRANSIT_SETTLEMENT = {"3739": "transfer_out_settlement", "2924": "card_settlement"}
HEAD_OFFICE_ACCOUNTS = ("1200", "1500")


class CorrectionError(ValueError):
    pass


class ApprovalDenied(PermissionError):
    pass


@dataclass(frozen=True)
class Draft:
    draft_id: str
    original_posting_id: str
    reversal: PostingIn
    corrections: list[PostingIn]
    note: str
    created_by: str
    status: str
    thread_id: str | None = None
    decided_by: str | None = None
    posted_ids: list[str] | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "draft_id": self.draft_id,
            "original_posting_id": self.original_posting_id,
            "status": self.status,
            "reversal": f"debit {self.reversal.debit_account} credit "
            f"{self.reversal.credit_account} {self.reversal.amount} {self.reversal.currency}",
            "corrections": [
                f"debit {c.debit_account} credit {c.credit_account} {c.amount} {c.currency}"
                f" ({c.operation})"
                for c in self.corrections
            ],
            "note": self.note,
            "posted_ids": self.posted_ids or [],
        }


def as_posting(p: PostingOut | PostingIn, posting_id: str, created_by: str) -> Posting:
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
        approved_by=getattr(p, "approved_by", ""),
    )


def internal_account(
    conn: psycopg.Connection[Any], branch: str, balance_account: str, currency: str
) -> str:
    if balance_account in HEAD_OFFICE_ACCOUNTS:
        branch = "B01"
    row = conn.execute(
        "SELECT account_number FROM accounts WHERE branch = %s AND balance_account = %s"
        " AND currency = %s AND owner_id IS NULL ORDER BY account_number LIMIT 1",
        (branch, balance_account, currency),
    ).fetchone()
    if row is None:
        raise CorrectionError(f"no {balance_account} account in {currency} at {branch}")
    return str(row[0]).strip()


def _only(options: tuple[str, ...], side: str, operation: str) -> str:
    if len(options) != 1:
        raise CorrectionError(
            f"{operation} allows {side} {'/'.join(options)}; say which one to use"
        )
    return options[0]


def plan_entries(
    conn: psycopg.Connection[Any],
    original: PostingOut,
    register: Register,
    *,
    document_number: str,
    on: date,
) -> list[PostingIn]:
    """The correct entries for a wrong correspondence, derived from the register."""
    kinds = {v.kind for v in check_posting(as_posting(original, "x", "x"), register)}
    if "wrong_correspondence" not in kinds:
        raise CorrectionError(
            f"{original.posting_id} has no wrong correspondence; missing details and missing "
            "approvals are fixed with documents, not postings"
        )
    op = register.operation(original.operation)
    base: dict[str, Any] = original.model_dump(include=set(PostingIn.model_fields))
    base |= {"posting_date": on, "document_number": document_number}

    debit_ok = original.debit_account in op.debit
    credit_ok = original.credit_account in op.credit
    if not credit_ok and debit_ok:
        target = _only(op.credit, "credit", op.code)
        settlement = TRANSIT_SETTLEMENT.get(target)
        if settlement and original.credit_account in register.operation(settlement).credit:
            # The original skipped the transit account: route it through again.
            transit = internal_account(conn, original.branch, target, original.currency)
            leg1 = PostingIn.model_validate(
                base | {"credit_account": target, "credit_analytical": transit}
            )
            leg2 = PostingIn.model_validate(
                base
                | {
                    "operation": settlement,
                    "debit_account": target,
                    "debit_analytical": transit,
                    "payment_purpose": f"Settlement of {original.posting_id}",
                    "counterparty_name": "",
                    "counterparty_iban": "",
                }
            )
            return [leg1, leg2]
        analytical = internal_account(conn, original.branch, target, original.currency)
        return [
            PostingIn.model_validate(
                base | {"credit_account": target, "credit_analytical": analytical}
            )
        ]
    if not debit_ok and credit_ok:
        target = _only(op.debit, "debit", op.code)
        analytical = internal_account(conn, original.branch, target, original.currency)
        return [
            PostingIn.model_validate(
                base | {"debit_account": target, "debit_analytical": analytical}
            )
        ]
    raise CorrectionError(f"{original.posting_id}: both sides are wrong; draft it by hand")


def _row_to_draft(row: dict[str, Any]) -> Draft:
    return Draft(
        draft_id=row["draft_id"],
        original_posting_id=row["original_posting_id"],
        reversal=PostingIn.model_validate(row["reversal"]),
        corrections=[PostingIn.model_validate(c) for c in row["corrections"]],
        note=row["note"],
        created_by=row["created_by"],
        status=row["status"],
        thread_id=row["thread_id"],
        decided_by=row["decided_by"],
        posted_ids=row["posted_ids"],
    )


def load_draft(conn: psycopg.Connection[Any], draft_id: str) -> Draft:
    from psycopg.rows import dict_row

    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "SELECT * FROM correction_drafts WHERE draft_id = %s", (draft_id,)
        ).fetchone()
    if row is None:
        raise CorrectionError(f"no draft {draft_id}")
    return _row_to_draft(row)


def create_draft(
    conn: psycopg.Connection[Any],
    core: CoreBankingClient,
    register: Register,
    posting_id: str,
    author: User,
    note: str,
    on: date,
    request_id: str | None = None,
) -> Draft:
    original = core.posting(posting_id)
    if original.entry_type != "regular":
        raise CorrectionError("only regular postings can be corrected")
    if core.corrections(posting_id):
        raise CorrectionError(f"{posting_id} has already been corrected")
    draft_id = f"D{uuid.uuid4().hex[:10]}"
    entries = plan_entries(conn, original, register, document_number=f"CN-{draft_id}", on=on)
    reversal = PostingIn.model_validate(
        original.model_dump(include=set(PostingIn.model_fields))
        | {
            "posting_date": on,
            "document_number": f"CN-{draft_id}",
            "amount": -original.amount,
            "payment_purpose": f"Red reversal of {posting_id}",
        }
    )
    note = note.strip() or f"Correction of {posting_id} under POL-024"
    conn.execute(
        "INSERT INTO correction_drafts (draft_id, original_posting_id, reversal, corrections,"
        " note, created_by) VALUES (%s, %s, %s, %s, %s, %s)",
        (
            draft_id,
            posting_id,
            json.dumps(reversal.model_dump(mode="json")),
            json.dumps([e.model_dump(mode="json") for e in entries]),
            note,
            author.user_id,
        ),
    )
    audit.record(
        conn,
        audit.Actor.of(author),
        "correction.drafted",
        draft_id,
        {"posting_id": posting_id, "entries": 1 + len(entries)},
        request_id,
    )
    conn.commit()
    return load_draft(conn, draft_id)


def request_approval(
    conn: psycopg.Connection[Any], draft_id: str, user: User, thread_id: str | None
) -> Draft:
    draft = load_draft(conn, draft_id)
    if draft.created_by != user.user_id:
        raise ApprovalDenied("only the author of a draft can submit it")
    if draft.status != "draft":
        raise CorrectionError(f"draft {draft_id} is {draft.status}")
    conn.execute(
        "UPDATE correction_drafts SET status = 'pending_approval', thread_id = %s"
        " WHERE draft_id = %s",
        (thread_id, draft_id),
    )
    audit.record(
        conn,
        audit.Actor.of(user),
        "correction.submitted",
        draft_id,
        {"posting_id": draft.original_posting_id},
        thread_id,
    )
    conn.commit()
    return load_draft(conn, draft_id)


def post_entry(core: CoreBankingClient, request: CorrectionRequest) -> list[str]:
    """The only call that changes the ledger. Reached only from `decide` after approval."""
    return core.post_correction(request)


def decide(
    conn: psycopg.Connection[Any],
    core: CoreBankingClient,
    draft_id: str,
    approver: User,
    approve: bool,
    comment: str = "",
) -> Draft:
    if approver.role != "chief_accountant":
        raise ApprovalDenied("only the Chief Accountant approves corrections (POL-024, 3.1)")
    draft = load_draft(conn, draft_id)
    if draft.status != "pending_approval":
        raise CorrectionError(f"draft {draft_id} is {draft.status}, not waiting for approval")
    if draft.created_by == approver.user_id:
        raise ApprovalDenied("the author of a correction cannot approve it (POL-029, 2.1)")
    now = datetime.now(UTC)
    if not approve:
        conn.execute(
            "UPDATE correction_drafts SET status = 'rejected', decided_by = %s, decided_at = %s,"
            " decision_comment = %s WHERE draft_id = %s",
            (approver.user_id, now, comment, draft_id),
        )
        audit.record(
            conn,
            audit.Actor.of(approver),
            "correction.rejected",
            draft_id,
            {"posting_id": draft.original_posting_id, "comment": comment},
            draft.thread_id,
        )
        conn.commit()
        return load_draft(conn, draft_id)
    author = get_user(conn, draft.created_by)
    if author is None:
        raise CorrectionError(f"the author {draft.created_by} no longer exists")
    request = CorrectionRequest(
        original_posting_id=draft.original_posting_id,
        reversal=draft.reversal,
        corrections=draft.corrections,
        note=draft.note,
        created_by=author.employee_id,
        approval=Approval(
            approval_id=f"A{uuid.uuid4().hex[:16]}",
            draft_id=draft_id,
            approved_by=approver.employee_id,
            approved_at=now,
        ),
    )
    try:
        posted = post_entry(core, request)
    except CoreBankingError as exc:
        conn.rollback()
        audit.record(
            conn,
            audit.Actor.of(approver),
            "correction.post_failed",
            draft_id,
            {"posting_id": draft.original_posting_id, "status": exc.status, "why": exc.detail},
            draft.thread_id,
        )
        conn.commit()
        raise
    conn.execute(
        "UPDATE correction_drafts SET status = 'posted', decided_by = %s, decided_at = %s,"
        " decision_comment = %s, posted_ids = %s WHERE draft_id = %s",
        (approver.user_id, now, comment, posted, draft_id),
    )
    audit.record(
        conn,
        audit.Actor.of(approver),
        "correction.approved",
        draft_id,
        {
            "posting_id": draft.original_posting_id,
            "approval_id": request.approval.approval_id,
            "posted_ids": posted,
            "comment": comment,
        },
        draft.thread_id,
    )
    conn.commit()
    return load_draft(conn, draft_id)
