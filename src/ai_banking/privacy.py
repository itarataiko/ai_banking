"""Masking of personal data before any model call (non-negotiable 3).

IBANs, phone numbers and 10-digit tax numbers are replaced with labels such as [IBAN_1] and
restored in the answer. Names need the customer list and arrive in stage 5; until then the RAG path
sends only policy text, which has no personal data, and the user's question, masked here.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("IBAN", re.compile(r"\bUA\d{2}(?:\s?\d){25}\b")),
    ("PHONE", re.compile(r"\+380[\s-]?\d{2}[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}\b")),
    ("TAX_NUMBER", re.compile(r"(?<![\d.,])\d{10}(?![\d.,]\d)")),
)


@dataclass
class Masked:
    text: str
    labels: dict[str, str] = field(default_factory=dict)  # label -> original value

    def restore(self, text: str) -> str:
        for label, value in self.labels.items():
            text = text.replace(label, value)
        return text


def mask(text: str) -> Masked:
    labels: dict[str, str] = {}
    seen: dict[str, str] = {}
    counters: dict[str, int] = {}

    for kind, pattern in PATTERNS:

        def replace(m: re.Match[str], kind: str = kind) -> str:
            value = m.group(0)
            if value not in seen:
                counters[kind] = counters.get(kind, 0) + 1
                label = f"[{kind}_{counters[kind]}]"
                seen[value] = label
                labels[label] = value
            return seen[value]

        text = pattern.sub(replace, text)
    return Masked(text, labels)


def contains_personal_data(text: str) -> bool:
    return any(p.search(text) for _, p in PATTERNS)


class Masker:
    """Masking that lasts a whole agent run: the same value keeps the same label throughout.

    Besides the patterns above it masks known names (customers, employees) inside free text, and
    whole fields such as a counterparty's name. `labels` can be stored and a Masker rebuilt from
    them, so a run paused for approval restores the same labels when it resumes.
    """

    def __init__(self, names: Iterable[str] = (), labels: dict[str, str] | None = None) -> None:
        self.labels: dict[str, str] = dict(labels or {})
        self._by_value = {v: k for k, v in self.labels.items()}
        known = sorted({n for n in names if len(n) >= 4}, key=len, reverse=True)
        self._names = re.compile("|".join(map(re.escape, known))) if known else None

    def _label(self, kind: str, value: str) -> str:
        if value in self._by_value:
            return self._by_value[value]
        n = sum(1 for label in self.labels if label.startswith(f"[{kind}_")) + 1
        label = f"[{kind}_{n}]"
        self.labels[label] = value
        self._by_value[value] = label
        return label

    def field(self, kind: str, value: str) -> str:
        return self._label(kind, value) if value else ""

    def text(self, text: str) -> str:
        if not text:
            return text
        for kind, pattern in PATTERNS:
            text = pattern.sub(self._replacer(kind), text)
        if self._names is not None:
            text = self._names.sub(self._replacer("NAME"), text)
        return text

    def _replacer(self, kind: str) -> Callable[[re.Match[str]], str]:
        def replace(m: re.Match[str]) -> str:
            return self._label(kind, m.group(0))

        return replace

    def restore(self, text: str) -> str:
        for label in sorted(self.labels, key=len, reverse=True):
            text = text.replace(label, self.labels[label])
        return text
