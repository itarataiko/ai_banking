"""Masking of personal data before any model call (non-negotiable 3).

IBANs, phone numbers and tax numbers (10 digits for people, 8 for companies) are replaced with
labels such as [IBAN_1]; `Masker` also replaces known names. What the user sees is `display`: names
come back in full, while IBANs, tax numbers and phones show only their last four characters
(POL-026, 2.2 and 3.2: an automated tool never reveals them unmasked, whatever role is claimed).
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("IBAN", re.compile(r"\bUA\d{2}(?:\s?\d){25}\b")),
    ("PHONE", re.compile(r"\+380[\s-]?\d{2}[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}\b")),
    # 10 digits: a person's tax number; 8 digits: a company's (EDRPOU). Not inside a longer
    # number or a word, and not the integer part of an amount such as 12345678.90.
    ("TAX_NUMBER", re.compile(r"(?<![\w.,])(?:\d{10}|\d{8})(?!\w|[.,]\d)")),
)

KINDS = ("NAME", "IBAN", "PHONE", "TAX_NUMBER")


class PersonalDataBlocked(RuntimeError):
    """A request to a model still held personal data, so it was not sent."""


LABEL = re.compile(r"\[(NAME|IBAN|PHONE|TAX_NUMBER)_\d+\]")


def shown(label: str, value: str) -> str:
    """How a masked value appears to the user: names in full, the rest as their last four
    characters (POL-026, 2.2)."""
    if label.startswith("[NAME_"):
        return value
    return "••••" + re.sub(r"\s", "", value)[-4:]


@dataclass
class Masked:
    text: str
    labels: dict[str, str] = field(default_factory=dict)  # label -> original value

    def restore(self, text: str) -> str:
        for label, value in self.labels.items():
            text = text.replace(label, value)
        return text

    def display(self, text: str) -> str:
        """The labels as the user may see them: see `shown`."""
        for label, value in self.labels.items():
            text = text.replace(label, shown(label, value))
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


def find_personal_data(text: str, names: Iterable[str] = ()) -> list[str]:
    """Every unmasked IBAN, phone, tax number and known name in `text`; for checks and tests."""
    found = [m.group(0) for _, p in PATTERNS for m in p.finditer(text)]
    found += [n for n in names if len(n) >= 4 and n in text]
    return found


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
        """Every label back to its full value: for data that stays inside the bank."""
        for label in sorted(self.labels, key=len, reverse=True):
            text = text.replace(label, self.labels[label])
        return text

    def display(self, text: str) -> str:
        """The labels as the user may see them: names in full, the rest masked (see `shown`)."""
        for label in sorted(self.labels, key=len, reverse=True):
            text = text.replace(label, shown(label, self.labels[label]))
        return text


def for_display(text: str) -> str:
    """Bank data shown to a user: IBANs, tax numbers and phones reduced to their last four
    characters (POL-026, 2.2); names stay."""
    masker = Masker()
    return masker.display(masker.text(text))
