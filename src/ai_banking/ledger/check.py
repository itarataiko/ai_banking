"""The deterministic posting checker: code, not the model, decides whether a posting breaks a rule.

The stage 4 agent calls this; the model only explains the result. The generator's planted errors
are exactly what this checker finds, which the tests verify.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from ai_banking.ledger.rules import Register

ViolationKind = Literal["wrong_correspondence", "missing_field", "limit_exceeded"]

# POL-025, 2.2: a purpose made only of digits, spaces or punctuation counts as missing.
_HAS_WORD = re.compile(r"[^\W\d_]{2,}")


@dataclass(frozen=True)
class Posting:
    posting_id: str
    posting_date: date
    branch: str
    document_number: str
    operation: str
    debit_account: str
    credit_account: str
    amount: Decimal
    currency: str
    payment_purpose: str
    counterparty_name: str
    counterparty_iban: str
    created_by: str
    approved_by: str
    # POL-024: a correction is a red reversal of the original plus the correct entry.
    entry_type: str = "regular"
    corrects: str = ""


@dataclass(frozen=True)
class Violation:
    kind: ViolationKind
    rule: str
    detail: str


def _is_present(field: str, value: str) -> bool:
    if field == "payment_purpose":
        return bool(_HAS_WORD.search(value))
    return bool(value.strip())


def check_posting(p: Posting, register: Register) -> list[Violation]:
    op = register.operation(p.operation)
    found: list[Violation] = []
    if p.entry_type == "reversal":
        # A red reversal repeats the original's accounts with a negative amount on purpose.
        return found

    if p.debit_account not in op.debit or p.credit_account not in op.credit:
        found.append(
            Violation(
                "wrong_correspondence",
                op.policy,
                f"{op.code} allows debit {'/'.join(op.debit)} and credit {'/'.join(op.credit)}, "
                f"got debit {p.debit_account} and credit {p.credit_account}",
            )
        )

    for field in op.required:
        if not _is_present(field, getattr(p, field)):
            found.append(Violation("missing_field", "POL-025", f"{field} is missing"))

    limit = register.limit_for(op.code, p.posting_date)
    if limit is not None and register.to_uah(p.amount, p.currency) > limit.threshold_uah:
        if not p.approved_by:
            found.append(
                Violation(
                    "limit_exceeded",
                    limit.policy,
                    f"above UAH {limit.threshold_uah:,} without approval",
                )
            )
        elif p.approved_by == p.created_by:
            found.append(
                Violation(
                    "limit_exceeded", "POL-029, 2.1", "approved by the employee who created it"
                )
            )
    return found
