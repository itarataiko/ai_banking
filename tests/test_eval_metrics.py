import pytest

from ai_banking.evals.metrics import (
    fact_recall,
    passes,
    percentile,
    recall_at_k,
    reciprocal_rank,
)
from ai_banking.evals.rag import load_questions, select

A = ("POL-008", 1, "2.1")
B = ("POL-008", 1, "2.2")
C = ("POL-012", 2, "2.2")


def test_recall_at_k_counts_relevant_clauses_found_in_the_top_k() -> None:
    ranked = [{C}, {A}, set(), set(), set(), {B}]
    assert recall_at_k({A, B}, ranked, 5) == 0.5
    assert recall_at_k({A, B}, ranked, 6) == 1.0


def test_reciprocal_rank_is_one_over_the_first_relevant_position() -> None:
    assert reciprocal_rank({A}, [{C}, {A, B}]) == 0.5
    assert reciprocal_rank({A}, [{C}]) == 0.0


def test_fact_recall_ignores_case_and_thousands_separators() -> None:
    answer = "Approval is needed above UAH 100 000 by the Cash Supervisor."
    assert fact_recall(["100,000", "cash supervisor"], answer) == 1.0
    assert fact_recall(["150,000", "cash supervisor"], answer) == 0.5


def test_percentiles_and_thresholds() -> None:
    values = [float(v) for v in range(1, 101)]
    assert percentile(values, 50) == pytest.approx(50.5, abs=0.5)
    assert percentile(values, 95) == pytest.approx(95.05, abs=0.5)
    assert passes("recall_at_5", 0.9) is True
    assert passes("latency_p95_ms", 12_000) is False
    assert passes("unknown", 1.0) is None


def test_a_limited_run_keeps_every_question_type() -> None:
    picked = select(load_questions(), 12)
    assert len(picked) == 12
    assert {q.type for q in picked} == {"standard", "version", "unanswerable"}


def test_report_commit_names_a_commit_and_marks_uncommitted_code() -> None:
    import re

    from ai_banking.evals.rag import git_commit

    assert re.fullmatch(r"[0-9a-f]{7,}(-dirty)?|unknown", git_commit())
