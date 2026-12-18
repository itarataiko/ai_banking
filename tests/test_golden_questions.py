"""The hand-written questions must be answerable from exactly the sections they cite."""

import json
from collections import Counter
from datetime import date
from typing import Any

import pytest

from ai_banking.datagen.policies import PolicyDoc, load_policies
from ai_banking.paths import GOLDEN_DIR


@pytest.fixture(scope="module")
def questions() -> list[dict[str, Any]]:
    path = GOLDEN_DIR / "questions.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def docs() -> dict[tuple[str, int], PolicyDoc]:
    return {(d.doc_id, d.version): d for d in load_policies()}


def section_text(doc: PolicyDoc, section: str) -> str:
    lines = [line for line in doc.body.splitlines() if line.startswith(section + " ")]
    assert len(lines) == 1, f"{doc.doc_id} v{doc.version} has no section {section}"
    return lines[0]


def test_sixty_questions_of_three_types(questions: list[dict[str, Any]]) -> None:
    assert len(questions) == 60
    assert Counter(q["type"] for q in questions) == {
        "standard": 40,
        "version": 10,
        "unanswerable": 10,
    }
    assert len({q["question_id"] for q in questions}) == 60


def test_every_key_fact_is_in_a_cited_section(
    questions: list[dict[str, Any]], docs: dict[tuple[str, int], PolicyDoc]
) -> None:
    for q in questions:
        if q["type"] == "unanswerable":
            assert q["sources"] == [] and q["must_include"] == []
            continue
        assert q["sources"] and q["must_include"], q["question_id"]
        cited = " ".join(
            section_text(docs[(s["doc_id"], s["version"])], s["section"]) for s in q["sources"]
        )
        for fact in q["must_include"]:
            assert fact in cited, f"{q['question_id']}: {fact!r} is not in the cited sections"


def test_standard_questions_cite_documents_in_force(
    questions: list[dict[str, Any]], docs: dict[tuple[str, int], PolicyDoc]
) -> None:
    for q in questions:
        if q["type"] == "standard":
            assert q["as_of"] is None
            for s in q["sources"]:
                assert docs[(s["doc_id"], s["version"])].status == "current", q["question_id"]


def test_version_questions_cite_the_version_in_force_on_their_date(
    questions: list[dict[str, Any]], docs: dict[tuple[str, int], PolicyDoc]
) -> None:
    pairs = Counter(q["question"] for q in questions if q["type"] == "version")
    assert max(pairs.values()) >= 2  # the same question asked on two dates
    for q in questions:
        if q["type"] != "version":
            continue
        as_of = date.fromisoformat(q["as_of"])
        for s in q["sources"]:
            doc = docs[(s["doc_id"], s["version"])]
            assert doc.effective_from <= as_of, q["question_id"]
            assert doc.effective_to is None or as_of <= doc.effective_to, q["question_id"]
