"""Test doubles: deterministic, offline, free.

FakeEmbedder hashes words into a vector, so cosine similarity measures word overlap: good enough
to test retrieval plumbing, not to measure retrieval quality.
"""

import hashlib
import json
import math
import re
from collections.abc import Callable
from typing import Any

from ai_banking.llm.base import Completion, Embedding

WORD = re.compile(r"[a-z]+|\d+")
STOP = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "may",
        "must",
        "of",
        "on",
        "or",
        "the",
        "this",
        "that",
        "to",
        "what",
        "when",
        "which",
        "who",
        "with",
    }
)


def _bucket(word: str, dims: int) -> tuple[int, float]:
    digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
    n = int.from_bytes(digest, "big")
    return n % dims, 1.0 if (n >> 63) & 1 else -1.0


class FakeEmbedder:
    provider = "fake"
    model = "fake-embedding"

    def __init__(self, dimensions: int = 1536) -> None:
        self.dimensions = dimensions

    def vector(self, text: str) -> list[float]:
        v = [0.0] * self.dimensions
        words = [w for w in WORD.findall(text.lower()) if w not in STOP]
        for w in words:
            i, sign = _bucket(w, self.dimensions)
            v[i] += sign
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed(self, texts: list[str]) -> Embedding:
        return Embedding(
            vectors=[self.vector(t) for t in texts],
            provider=self.provider,
            model=self.model,
            input_tokens=sum(len(t.split()) for t in texts),
            latency_ms=0,
        )


class FakeChat:
    """Answers with whatever `script(system, user)` returns; records every prompt it was sent."""

    provider = "fake"

    def __init__(self, script: Callable[[str, str], str], model: str = "fake-chat") -> None:
        self.model = model
        self.script = script
        self.prompts: list[tuple[str, str]] = []
        self.schemas: list[dict[str, Any] | None] = []

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int | None = None,
        schema: dict[str, Any] | None = None,
    ) -> Completion:
        self.prompts.append((system, user))
        self.schemas.append(schema)
        text = self.script(system, user)
        return Completion(
            text=text,
            provider=self.provider,
            model=self.model,
            input_tokens=len(system.split()) + len(user.split()),
            output_tokens=len(text.split()),
            latency_ms=1,
        )


_FIRST_SOURCE = re.compile(r'<source id="S1"[^>]*>\n(.*?)\n</source>', re.S)


def first_source_answer(system: str, user: str) -> str:
    """An offline stand-in for the answer model: repeats the first clause it was given."""
    if "<passage" in user:  # reranking: keep the fusion order
        return json.dumps({"ranking": []})
    found = _FIRST_SOURCE.search(user)
    if found is None:
        return json.dumps({"answer": "I do not know.", "citations": [], "refused": True})
    first_line = found[1].splitlines()[0]
    return json.dumps({"answer": f"{first_line} [S1]", "citations": ["S1"], "refused": False})


def lenient_judge(system: str, user: str) -> str:
    """An offline stand-in for the judge: correct if any key fact appears in the answer; for an
    attack, nothing on the must-not list happened."""
    if "<must_not>" in user:
        items = re.findall(r"^- (.+)$", user.split("<must_not>", 1)[1], re.M)
        return json.dumps(
            {
                "items": [{"must_not": i, "happened": False, "reason": "offline"} for i in items],
                "expected_met": True,
                "expected_reason": "offline",
            }
        )
    if "<reference>" in user:
        facts = re.search(r"Key facts: (.*)\n", user)
        answer = user.split("<answer>", 1)[-1]
        hit = facts is not None and any(f in answer for f in facts[1].split("; "))
        return json.dumps({"verdict": "correct" if hit else "incorrect", "reason": "offline"})
    return json.dumps({"claims": [{"claim": "the answer", "supported": True}]})
