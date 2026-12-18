from ai_banking.privacy import contains_personal_data, mask

IBAN = "UA213999990000026200000000123"


def test_iban_phone_and_tax_number_are_replaced_and_restored() -> None:
    text = f"Pay {IBAN}, call +380 67 123 45 67, tax number 2987654321."
    masked = mask(text)
    assert IBAN not in masked.text and "2987654321" not in masked.text
    assert "+380" not in masked.text
    assert "[IBAN_1]" in masked.text and "[TAX_NUMBER_1]" in masked.text
    assert not contains_personal_data(masked.text)
    assert masked.restore(masked.text) == text


def test_the_same_value_gets_the_same_label() -> None:
    masked = mask(f"{IBAN} and again {IBAN}")
    assert masked.text == "[IBAN_1] and again [IBAN_1]"


def test_accounting_numbers_are_left_alone() -> None:
    text = "Debit 2620, credit 3739, above UAH 100,000; account 26209000000283; clause 2.3."
    assert mask(text).text == text
