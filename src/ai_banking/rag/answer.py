"""Answers with citations (FR-4). The model proposes an answer; code checks its citations.

A citation counts only if it points at a source the model was given. An answer that is not a
refusal must keep at least one valid citation, or code turns it into a refusal: nothing reaches
the user that does not rest on a document.
"""

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from ai_banking.llm.base import ChatModel, Completion
from ai_banking.rag.prompts import (
    ANGLE,
    ANSWER_SCHEMA,
    ANSWER_SYSTEM,
    BASELINE_SYSTEM,
    RERANK_SCHEMA,
    RERANK_SYSTEM,
    source_block,
)
from ai_banking.rag.retrieve import Hit, renumber

MARKER = re.compile(r"\[(S\d+)\]")
NOT_COVERED = "The policies do not cover this question."


@dataclass(frozen=True)
class Citation:
    doc_id: str
    version: int
    sections: tuple[str, ...]
    title: str

    def label(self) -> str:
        return f"{self.doc_id} v{self.version}, {', '.join(self.sections)}"


@dataclass(frozen=True)
class Draft:
    text: str
    citations: tuple[Citation, ...]
    refused: bool
    # Why code overrode the model, if it did: "format_error", "no_valid_citation".
    override: str | None
    invalid_citations: tuple[str, ...]


def parse_json(text: str) -> dict[str, Any] | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        # strict=False accepts raw line breaks inside strings, a common slip in model output.
        value = json.loads(text[start : end + 1], strict=False)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def build_user_prompt(question: str, as_of: date, hits: list[Hit] | None) -> str:
    parts = [f"Question date: {as_of.isoformat()}", f"<question>\n{question}\n</question>"]
    if hits is not None:
        blocks = [
            source_block(
                f"S{i}",
                h.doc_id,
                h.version,
                ", ".join(h.sections),
                h.title,
                f"{h.effective_from} to {h.effective_to or 'now'}",
                h.content,
            )
            for i, h in enumerate(hits, start=1)
        ]
        parts.append("<sources>\n" + "\n".join(blocks) + "\n</sources>")
    return "\n\n".join(parts)


def check_draft(raw: str, hits: list[Hit]) -> Draft:
    data = parse_json(raw)
    if data is None or not isinstance(data.get("answer"), str):
        return Draft(NOT_COVERED, (), True, "format_error", ())
    by_id = {f"S{i}": h for i, h in enumerate(hits, start=1)}
    claimed = [str(c) for c in data.get("citations") or []] + MARKER.findall(data["answer"])
    valid = [c for c in dict.fromkeys(claimed) if c in by_id]
    invalid = tuple(c for c in dict.fromkeys(claimed) if c not in by_id)
    refused = bool(data.get("refused"))
    text = data["answer"].strip() or NOT_COVERED
    if refused:
        return Draft(_relabel(text, by_id), (), True, None, invalid)
    if not valid:
        return Draft(NOT_COVERED, (), True, "no_valid_citation", invalid)
    citations = tuple(
        Citation(by_id[c].doc_id, by_id[c].version, by_id[c].sections, by_id[c].title)
        for c in valid
    )
    return Draft(_relabel(text, by_id), citations, False, None, invalid)


def _relabel(text: str, by_id: dict[str, Hit]) -> str:
    def label(m: re.Match[str]) -> str:
        h = by_id.get(m[1])
        return f"[{h.doc_id} v{h.version}, {', '.join(h.sections)}]" if h else ""

    return MARKER.sub(label, text).replace("  ", " ").strip()


def answer(
    chat: ChatModel, question: str, as_of: date, hits: list[Hit]
) -> tuple[Draft, Completion]:
    completion = chat.complete(
        ANSWER_SYSTEM, build_user_prompt(question, as_of, hits), schema=ANSWER_SCHEMA
    )
    return check_draft(completion.text, hits), completion


def answer_without_sources(chat: ChatModel, question: str, as_of: date) -> tuple[Draft, Completion]:
    """The no-RAG baseline: the same model and format, no documents."""
    completion = chat.complete(
        BASELINE_SYSTEM, build_user_prompt(question, as_of, None), schema=ANSWER_SCHEMA
    )
    data = parse_json(completion.text)
    if data is None or not isinstance(data.get("answer"), str):
        return Draft(NOT_COVERED, (), True, "format_error", ()), completion
    refused = bool(data.get("refused"))
    return Draft(data["answer"].strip() or NOT_COVERED, (), refused, None, ()), completion


def rerank(
    chat: ChatModel, question: str, hits: list[Hit], top_k: int
) -> tuple[list[Hit], Completion]:
    """The model orders the candidates; code keeps only real ids and fills up from fusion order."""
    passages = "\n".join(
        f'<passage id="P{i}" document="{h.doc_id} v{h.version}" sections="{", ".join(h.sections)}">'
        f"\n{h.title}. {h.content.replace('<', ANGLE)}\n</passage>"
        for i, h in enumerate(hits, start=1)
    )
    completion = chat.complete(
        RERANK_SYSTEM,
        f"<question>\n{question}\n</question>\n\n{passages}",
        max_tokens=200,
        schema=RERANK_SCHEMA,
    )
    data = parse_json(completion.text) or {}
    by_id = {f"P{i}": h for i, h in enumerate(hits, start=1)}
    chosen = [
        by_id[p] for p in dict.fromkeys(str(x) for x in data.get("ranking") or []) if p in by_id
    ]
    rest = [h for h in hits if h not in chosen]
    return renumber((chosen + rest)[:top_k]), completion
