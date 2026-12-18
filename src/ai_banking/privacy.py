"""Masking of personal data before any model call (non-negotiable 3).

IBANs, phone numbers and 10-digit tax numbers are replaced with labels such as [IBAN_1] and
restored in the answer. Names need the customer list and arrive in stage 5; until then the RAG path
sends only policy text, which has no personal data, and the user's question, masked here.
"""

import re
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
