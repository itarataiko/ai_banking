"""Parsing and chunking of the policies, Markdown and PDF alike."""

from pathlib import Path

import pytest

from ai_banking.datagen.policies import load_policies, render_pdf
from ai_banking.rag.chunk import make_chunks
from ai_banking.rag.parse import ParseError, parse_file, parse_lines


def test_every_policy_parses_into_numbered_clauses() -> None:
    for doc in load_policies():
        parsed = parse_file(doc.source, doc.doc_id, doc.version)
        assert parsed.title == doc.title or parsed.title.startswith(doc.title)
        sections = [c.section for c in parsed.clauses]
        assert sections == sorted(set(sections), key=lambda s: tuple(map(int, s.split("."))))


def test_pdf_gives_the_same_clauses_as_its_markdown_source(tmp_path: Path) -> None:
    pdf_docs = [d for d in load_policies() if d.format == "pdf"]
    assert len(pdf_docs) == 8
    for doc in pdf_docs:
        pdf = tmp_path / doc.file_name
        render_pdf(doc, pdf)
        assert parse_file(pdf, doc.doc_id, doc.version) == parse_file(
            doc.source, doc.doc_id, doc.version
        )


def test_a_wrapped_line_that_starts_with_a_number_stays_in_its_clause() -> None:
    lines = [
        "POL-999 Test",
        "1. Scope",
        "1.1 The limit is set by section",
        "4.1 of another policy.",
        "1.2 Second clause.",
    ]
    parsed = parse_lines(lines, "POL-999", 1)
    assert [c.section for c in parsed.clauses] == ["1.1", "1.2"]
    assert parsed.clauses[0].text == "The limit is set by section 4.1 of another policy."


def test_a_file_without_clauses_is_an_error() -> None:
    with pytest.raises(ParseError):
        parse_lines(["Just prose."], "POL-999", 1)


def test_chunks_are_windows_of_clauses_with_overlap() -> None:
    doc = next(d for d in load_policies() if d.doc_id == "POL-008")
    parsed = parse_file(doc.source, doc.doc_id, doc.version)
    singles = make_chunks(parsed)
    assert [c.sections for c in singles] == [(c.section,) for c in parsed.clauses]
    assert singles[0].chunk_id == "POL-008_v1#1.1"
    pairs = make_chunks(parsed, size=2, overlap=1)
    assert len(pairs) == len(parsed.clauses) - 1
    assert pairs[0].sections[1] == pairs[1].sections[0]
    assert "POL-008 Outgoing customer transfers" in singles[0].embedding_text()
    with pytest.raises(ValueError):
        make_chunks(parsed, size=2, overlap=2)
