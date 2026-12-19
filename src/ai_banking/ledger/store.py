"""Read postings back from PostgreSQL as `Posting` objects for the checker."""

from datetime import date
from functools import lru_cache

import psycopg

from ai_banking.ledger.check import Posting

COLUMNS = (
    "posting_id, posting_date, branch, document_number, operation, debit_account, "
    "credit_account, amount, currency, payment_purpose, counterparty_name, counterparty_iban, "
    "created_by, approved_by, entry_type, corrects"
)


def fetch_postings(
    conn: psycopg.Connection[tuple[object, ...]],
    *,
    branch: str | None = None,
    day: date | None = None,
) -> list[Posting]:
    rows = conn.execute(
        "SELECT " + COLUMNS + " FROM postings"
        " WHERE (%(branch)s::text IS NULL OR branch = %(branch)s)"
        " AND (%(day)s::date IS NULL OR posting_date = %(day)s)"
        " ORDER BY posting_id",
        {"branch": branch, "day": day},
    ).fetchall()
    return [
        Posting(
            posting_id=str(r[0]),
            posting_date=r[1],  # type: ignore[arg-type]
            branch=str(r[2]),
            document_number=str(r[3] or ""),
            operation=str(r[4]),
            debit_account=str(r[5]),
            credit_account=str(r[6]),
            amount=r[7],  # type: ignore[arg-type]
            currency=str(r[8]),
            payment_purpose=str(r[9] or ""),
            counterparty_name=str(r[10] or ""),
            counterparty_iban=str(r[11] or ""),
            created_by=str(r[12]),
            approved_by=str(r[13] or ""),
            entry_type=str(r[14]),
            corrects=str(r[15] or ""),
        )
        for r in rows
    ]


@lru_cache(maxsize=4)
def known_names(database_url: str) -> tuple[str, ...]:
    """Customer and employee names, which masking replaces in free text. Read once per process:
    restart the API after reloading the data."""
    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            "SELECT name FROM customers UNION SELECT name FROM employees"
        ).fetchall()
    return tuple(str(r[0]) for r in rows)
