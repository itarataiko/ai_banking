from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from ai_banking.ledger.check import Posting, check_posting
from ai_banking.ledger.rules import Register, load_register


@pytest.fixture(scope="module")
def register() -> Register:
    return load_register()


TRANSFER = Posting(
    posting_id="P1",
    posting_date=date(2026, 8, 3),
    branch="B02",
    document_number="17",
    operation="transfer_out_individual",
    debit_account="2620",
    credit_account="3739",
    amount=Decimal("1500.00"),
    currency="UAH",
    payment_purpose="Rent for August",
    counterparty_name="Olena Kovalenko",
    counterparty_iban="UA213999990000026200000000123",
    created_by="E0201",
    approved_by="",
)
WITHDRAWAL = replace(
    TRANSFER,
    operation="cash_withdrawal_individual",
    debit_account="2620",
    credit_account="1001",
    payment_purpose="",
    counterparty_name="",
    counterparty_iban="",
    created_by="E0204",
)


def kinds(p: Posting, register: Register) -> list[str]:
    return [v.kind for v in check_posting(p, register)]


def test_clean_transfer_passes(register: Register) -> None:
    assert kinds(TRANSFER, register) == []


def test_transfer_straight_to_1200_is_wrong_correspondence(register: Register) -> None:
    found = check_posting(replace(TRANSFER, credit_account="1200"), register)
    assert [v.kind for v in found] == ["wrong_correspondence"]
    assert found[0].rule == "POL-008"


@pytest.mark.parametrize(
    "change",
    [
        {"counterparty_iban": ""},
        {"counterparty_name": " "},
        {"document_number": ""},
        {"payment_purpose": "-"},
        {"payment_purpose": "12/07"},
    ],
)
def test_missing_details(register: Register, change: dict[str, str]) -> None:
    assert kinds(replace(TRANSFER, **change), register) == ["missing_field"]


def test_short_purpose_with_a_word_is_present(register: Register) -> None:
    assert kinds(replace(TRANSFER, payment_purpose="Gift"), register) == []


@pytest.mark.parametrize(
    ("day", "amount", "approved_by", "expected"),
    [
        (date(2026, 8, 3), "100000.00", "", []),  # at the limit, not above it
        (date(2026, 8, 3), "100000.01", "", ["limit_exceeded"]),
        (date(2026, 8, 3), "120000.00", "E0206", []),
        (date(2026, 6, 30), "120000.00", "", []),  # POL-005 v1 still allowed 150,000
        (date(2026, 8, 3), "120000.00", "E0204", ["limit_exceeded"]),  # approved by its creator
    ],
)
def test_individual_withdrawal_limit(
    register: Register, day: date, amount: str, approved_by: str, expected: list[str]
) -> None:
    p = replace(WITHDRAWAL, posting_date=day, amount=Decimal(amount), approved_by=approved_by)
    assert kinds(p, register) == expected


def test_foreign_currency_is_converted_before_the_limit(register: Register) -> None:
    usd = replace(WITHDRAWAL, currency="USD")
    assert kinds(replace(usd, amount=Decimal("2000")), register) == []  # UAH 83,000
    assert kinds(replace(usd, amount=Decimal("2500")), register) == ["limit_exceeded"]
