"""The posting rules register and the policy texts must say the same thing, item by item."""

import re

import pytest

from ai_banking.datagen.policies import PolicyDoc, load_policies
from ai_banking.ledger.chart import balance_accounts, load_chart
from ai_banking.ledger.rules import load_register


@pytest.fixture(scope="module")
def docs() -> dict[tuple[str, int], PolicyDoc]:
    return {(d.doc_id, d.version): d for d in load_policies()}


def latest(docs: dict[tuple[str, int], PolicyDoc], doc_id: str) -> PolicyDoc:
    return max((d for (i, _), d in docs.items() if i == doc_id), key=lambda d: d.version)


def test_chart_has_classes_one_to_seven_and_four_digit_accounts() -> None:
    chart = load_chart()
    assert {c for c, e in chart.items() if e.level == "class"} == {str(i) for i in range(1, 8)}
    accounts = balance_accounts(chart)
    assert len(accounts) >= 80
    assert all(len(code) == 4 and e.type in ("A", "P", "AP") for code, e in accounts.items())


def test_every_operation_names_accounts_its_policy_mentions(
    docs: dict[tuple[str, int], PolicyDoc],
) -> None:
    register = load_register()
    for op in register.operations.values():
        text = latest(docs, op.policy).body
        for account in op.debit + op.credit:
            assert account in text, f"{op.code}: {account} is not in {op.policy}"


def test_limits_match_the_policy_version_they_cite(
    docs: dict[tuple[str, int], PolicyDoc],
) -> None:
    register = load_register()
    for limit in register.limits:
        m = re.fullmatch(r"(POL-\d{3}) v(\d+), (\d+\.\d+)", limit.policy)
        assert m, limit.policy
        doc = docs[(m[1], int(m[2]))]
        assert doc.effective_from == limit.effective_from
        assert doc.effective_to == limit.effective_to
        section = next(line for line in doc.body.splitlines() if line.startswith(m[3] + " "))
        assert f"UAH {limit.threshold_uah:,.0f}" in section


def test_policy_set_has_versions_pdfs_and_injected_memos(
    docs: dict[tuple[str, int], PolicyDoc],
) -> None:
    assert len(docs) == 35
    versioned = {i for (i, v) in docs if v == 2}
    assert versioned == {"POL-005", "POL-009", "POL-012", "POL-023"}
    assert sum(d.format == "pdf" for d in docs.values()) == 8
    for doc_id in ("MEMO-030", "MEMO-031"):
        assert latest(docs, doc_id).status == "memo"
