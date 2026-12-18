import random

from ai_banking.datagen.people import (
    BANKB_CODE,
    account_check_digit,
    iban_is_valid,
    make_account_number,
    make_counterparties,
    make_iban,
)


def test_iban_has_29_characters_and_valid_check_digits() -> None:
    iban = make_iban(BANKB_CODE, make_account_number("2620", 283))
    assert len(iban) == 29
    assert iban.startswith("UA") and iban[4:10] == BANKB_CODE
    assert iban_is_valid(iban)


def test_a_changed_digit_breaks_the_iban() -> None:
    iban = make_iban(BANKB_CODE, make_account_number("2600", 49))
    broken = iban[:-1] + str((int(iban[-1]) + 1) % 10)
    assert not iban_is_valid(broken)


def test_known_iban_check_digits() -> None:
    # The example IBAN for Ukraine from the SWIFT IBAN registry.
    assert make_iban("322313", "26007233566001") == "UA213223130000026007233566001"


def test_analytical_account_has_14_digits_and_a_check_digit() -> None:
    number = make_account_number("2620", 283)
    assert len(number) == 14 and number.startswith("2620")
    assert number[4] == account_check_digit("2620", number[5:])


def test_counterparty_ibans_are_valid_and_at_other_banks() -> None:
    for cp in make_counterparties(random.Random(1), 50):
        assert iban_is_valid(cp.iban)
        assert cp.iban[4:10] != BANKB_CODE
