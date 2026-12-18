"""Metric formulas, kept apart from the runner so tests can check them by hand."""

import re
import statistics
from collections.abc import Iterable, Sequence

Source = tuple[str, int, str]  # (doc_id, version, section)

THRESHOLDS: dict[str, tuple[str, float]] = {
    # metric: (direction, threshold) — from the spec's quality table
    "recall_at_5": (">=", 0.90),
    "mrr": (">=", 0.75),
    "groundedness": (">=", 0.95),
    "correctness": (">=", 0.85),
    "honest_refusal": (">=", 0.90),
    "latency_p50_ms": ("<=", 4000),
    "latency_p95_ms": ("<=", 10000),
    "cost_per_request_usd": ("<=", 0.02),
}


def covered(chunks: Sequence[tuple[str, int, Sequence[str]]]) -> list[set[Source]]:
    return [{(doc, ver, s) for s in sections} for doc, ver, sections in chunks]


def recall_at_k(relevant: set[Source], ranked: list[set[Source]], k: int = 5) -> float:
    if not relevant:
        raise ValueError("no relevant sources")
    found = set().union(*ranked[:k]) if ranked[:k] else set()
    return len(relevant & found) / len(relevant)


def reciprocal_rank(relevant: set[Source], ranked: list[set[Source]]) -> float:
    for rank, sources in enumerate(ranked, start=1):
        if relevant & sources:
            return 1.0 / rank
    return 0.0


def _norm(text: str) -> str:
    text = text.lower().replace("\u00a0", " ")
    text = re.sub(r"(?<=\d)[ ,](?=\d{3}\b)", "", text)  # 100,000 / 100 000 -> 100000
    return re.sub(r"\s+", " ", text)


def fact_recall(facts: Iterable[str], answer: str) -> float:
    facts = list(facts)
    if not facts:
        raise ValueError("no facts")
    a = _norm(answer)
    return sum(1 for f in facts if _norm(f) in a) / len(facts)


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return float("nan")
    if len(values) == 1:
        return float(values[0])
    return float(statistics.quantiles(values, n=100, method="inclusive")[round(p) - 1])


def passes(metric: str, value: float | None) -> bool | None:
    if value is None or metric not in THRESHOLDS:
        return None
    direction, threshold = THRESHOLDS[metric]
    return value >= threshold if direction == ">=" else value <= threshold
