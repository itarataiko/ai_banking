"""SQL behind the core banking API. Postings are only read here, except by `post_correction`."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

from core_banking.schemas import CorrectionRequest, PostingIn, PostingOut

SELECT = """
SELECT p.posting_id, p.posting_date, p.branch, coalesce(p.document_number, '') AS document_number,
       p.operation, o.family, p.debit_account, p.debit_analytical, p.credit_account,
       p.credit_analytical, p.amount, p.currency,
       coalesce(p.payment_purpose, '') AS payment_purpose,
       coalesce(p.counterparty_name, '') AS counterparty_name,
       coalesce(p.counterparty_iban, '') AS counterparty_iban,
       p.created_by, coalesce(p.approved_by, '') AS approved_by, p.entry_type,
       coalesce(p.corrects, '') AS corrects, coalesce(p.approval_id, '') AS approval_id
FROM postings p JOIN operations o ON o.code = p.operation
"""


@dataclass(frozen=True)
class Filter:
    branch: str | None = None
    day: date | None = None
    date_from: date | None = None
    date_to: date | None = None
    account: str | None = None
    family: str | None = None
    operation: str | None = None


def list_postings(
    conn: psycopg.Connection[Any], f: Filter, limit: int
) -> tuple[list[PostingOut], int]:
    where = []
    params: dict[str, Any] = {"limit": limit}
    if f.branch:
        where.append("p.branch = %(branch)s")
        params["branch"] = f.branch
    if f.day:
        where.append("p.posting_date = %(day)s")
        params["day"] = f.day
    if f.date_from:
        where.append("p.posting_date >= %(date_from)s")
        params["date_from"] = f.date_from
    if f.date_to:
        where.append("p.posting_date <= %(date_to)s")
        params["date_to"] = f.date_to
    if f.account:
        where.append("(p.debit_account = %(account)s OR p.credit_account = %(account)s)")
        params["account"] = f.account
    if f.family:
        where.append("o.family = %(family)s")
        params["family"] = f.family
    if f.operation:
        where.append("p.operation = %(operation)s")
        params["operation"] = f.operation
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with conn.cursor(row_factory=dict_row) as cur:
        total = cur.execute(
            "SELECT count(*) AS n FROM postings p JOIN operations o ON o.code = p.operation"
            + clause,
            params,
        ).fetchone()
        rows = cur.execute(
            SELECT + clause + " ORDER BY p.posting_id LIMIT %(limit)s", params
        ).fetchall()
    return [PostingOut(**r) for r in rows], int(total["n"]) if total else 0


def get_posting(conn: psycopg.Connection[Any], posting_id: str) -> PostingOut | None:
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(SELECT + " WHERE p.posting_id = %s", (posting_id,)).fetchone()
    return PostingOut(**row) if row else None


def corrections_of(conn: psycopg.Connection[Any], posting_id: str) -> list[PostingOut]:
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            SELECT + " WHERE p.corrects = %s ORDER BY p.posting_id", (posting_id,)
        ).fetchall()
    return [PostingOut(**r) for r in rows]


def employee_role(conn: psycopg.Connection[Any], employee_id: str) -> str | None:
    row = conn.execute(
        "SELECT role FROM employees WHERE employee_id = %s", (employee_id,)
    ).fetchone()
    return str(row[0]) if row else None


INSERT = """
INSERT INTO postings (posting_id, posting_date, branch, document_number, operation, debit_account,
    debit_analytical, credit_account, credit_analytical, amount, currency, payment_purpose,
    counterparty_name, counterparty_iban, created_by, approved_by, entry_type, corrects,
    approval_id)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""

LOCK_ID = 7_406_330_202


def _row(posting_id: str, p: PostingIn, req: CorrectionRequest, entry_type: str) -> tuple[Any, ...]:
    return (
        posting_id,
        p.posting_date,
        p.branch,
        p.document_number or None,
        p.operation,
        p.debit_account,
        p.debit_analytical,
        p.credit_account,
        p.credit_analytical,
        p.amount,
        p.currency,
        p.payment_purpose or None,
        p.counterparty_name or None,
        p.counterparty_iban or None,
        req.created_by,
        req.approval.approved_by,
        entry_type,
        req.original_posting_id,
        req.approval.approval_id,
    )


def post_correction(conn: psycopg.Connection[Any], req: CorrectionRequest) -> list[str]:
    """Writes the reversal and the correct entry in one transaction. Checks are the caller's."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        row = conn.execute(
            "SELECT coalesce(max(substr(posting_id, 2)::int), 0) FROM postings"
            " WHERE posting_id LIKE 'C%%'"
        ).fetchone()
        n = int(row[0]) if row else 0
        entries = [(req.reversal, "reversal")] + [(c, "correction") for c in req.corrections]
        ids = [f"C{n + i:07d}" for i in range(1, len(entries) + 1)]
        for posting_id, (entry, kind) in zip(ids, entries, strict=True):
            conn.execute(INSERT, _row(posting_id, entry, req, kind))
    return ids


def as_amount(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))
