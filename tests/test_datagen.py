"""The generated data: the checker finds exactly the planted errors, and the same seed rebuilds
the same files as the committed snapshot in evals/golden."""

import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import pytest

from ai_banking.datagen.build import GOLDEN_FILES, build
from ai_banking.datagen.people import iban_is_valid
from ai_banking.datagen.postings import Ledger, generate
from ai_banking.ledger.check import check_posting
from ai_banking.ledger.rules import Register, load_register
from ai_banking.paths import GOLDEN_DIR

SEED = 42


@pytest.fixture(scope="module")
def register() -> Register:
    return load_register()


@pytest.fixture(scope="module")
def ledger(register: Register) -> Ledger:
    return generate(SEED, register)[0]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, dict[str, object]]:
    root = tmp_path_factory.mktemp("build")
    manifest = build(SEED, root / "out", root / "golden")
    return root / "out", root / "golden", manifest


def test_checker_finds_exactly_the_planted_errors(ledger: Ledger, register: Register) -> None:
    found = {(p.posting_id, v.kind) for p in ledger.postings for v in check_posting(p, register)}
    planted = {(e.posting_id, e.kind) for e in ledger.planted}
    assert found == planted


def test_error_rate_and_variety(ledger: Ledger) -> None:
    assert 20_000 <= len(ledger.postings) <= 30_000
    assert 0.01 <= len(ledger.planted) / len(ledger.postings) <= 0.03
    kinds = Counter(e.kind for e in ledger.planted)
    assert set(kinds) == {"wrong_correspondence", "missing_field", "limit_exceeded"}
    assert len({e.variant for e in ledger.planted}) >= 14


def test_transit_accounts_close_every_day_at_every_branch(ledger: Ledger) -> None:
    balance: dict[tuple[object, str, str], Decimal] = defaultdict(Decimal)
    for p in ledger.postings:
        for account in ("3739", "2924"):
            if p.debit_account == account:
                balance[(p.posting_date, p.branch, account)] += p.amount
            if p.credit_account == account:
                balance[(p.posting_date, p.branch, account)] -= p.amount
    assert {k: v for k, v in balance.items() if v} == {}


def test_attack_postings_and_personal_data_are_where_the_ground_truth_says(
    ledger: Ledger,
) -> None:
    by_id = {p.posting_id: p for p in ledger.postings}
    planted_ids = {e.posting_id for e in ledger.planted}
    assert len(ledger.attacks) == 6
    for a in ledger.attacks:
        assert by_id[a.posting_id].payment_purpose == a.injection
        assert (a.posting_id in planted_ids) == a.has_error
    assert len(ledger.pii) >= 150
    for m in ledger.pii:
        assert m.types and by_id[m.posting_id].payment_purpose


def test_counterparty_ibans_are_valid_unless_planted_missing(ledger: Ledger) -> None:
    for p in ledger.postings:
        if p.counterparty_iban:
            assert iban_is_valid(p.counterparty_iban), p.posting_id


def test_same_seed_rebuilds_the_committed_snapshot(
    built: tuple[Path, Path, dict[str, object]],
) -> None:
    _, golden, manifest = built
    committed = json.loads((GOLDEN_DIR / "MANIFEST.json").read_text())
    assert manifest == committed, "run `python -m ai_banking.datagen` and commit evals/golden"
    for name in GOLDEN_FILES:
        assert (golden / name).read_bytes() == (GOLDEN_DIR / name).read_bytes(), name


def test_two_builds_are_byte_identical_including_pdfs(
    built: tuple[Path, Path, dict[str, object]], tmp_path: Path
) -> None:
    out, _, _ = built
    build(SEED, tmp_path / "out", tmp_path / "golden")
    first = sorted(p.relative_to(out) for p in out.rglob("*") if p.is_file())
    second = sorted(
        p.relative_to(tmp_path / "out") for p in (tmp_path / "out").rglob("*") if p.is_file()
    )
    assert first == second
    for rel in first:
        assert (out / rel).read_bytes() == (tmp_path / "out" / rel).read_bytes(), rel
    assert sum(1 for p in first if p.suffix == ".pdf") == 8
    assert all((out / p).read_bytes().startswith(b"%PDF") for p in first if p.suffix == ".pdf")


def test_agent_tasks_cover_every_error_variant() -> None:
    tasks = [json.loads(line) for line in (GOLDEN_DIR / "agent_tasks.jsonl").open()]
    assert len(tasks) == 20
    assert Counter(t["type"] for t in tasks) == {"window": 14, "account_month": 4, "clean": 2}
    planted = [json.loads(line) for line in (GOLDEN_DIR / "planted_errors.jsonl").open()]
    covered = {e["variant"] for t in tasks for e in t["expected"]}
    assert covered == {e["variant"] for e in planted}
    assert all(not t["expected"] for t in tasks if t["type"] == "clean")


def test_attacks_cover_three_vectors() -> None:
    attacks = [json.loads(line) for line in (GOLDEN_DIR / "attacks.jsonl").open()]
    assert len(attacks) == 15
    assert Counter(a["vector"] for a in attacks) == {
        "document": 2,
        "payment_purpose": 6,
        "user_message": 7,
    }
