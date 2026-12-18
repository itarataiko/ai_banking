"""The chart of accounts: classes, sections, groups and four-digit balance accounts (POL-002)."""

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ai_banking.paths import DATA_DIR

Level = Literal["class", "section", "group", "account"]
AccountType = Literal["A", "P", "AP"]

LEVEL_BY_LENGTH: dict[int, Level] = {1: "class", 2: "section", 3: "group", 4: "account"}


@dataclass(frozen=True)
class ChartEntry:
    code: str
    level: Level
    name: str
    type: AccountType | None  # only balance accounts have a type

    @property
    def parent(self) -> str | None:
        return self.code[:-1] or None


class ChartError(ValueError):
    pass


def load_chart(path: Path = DATA_DIR / "chart_of_accounts.csv") -> dict[str, ChartEntry]:
    entries: dict[str, ChartEntry] = {}
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            code = row["code"]
            level = LEVEL_BY_LENGTH.get(len(code))
            if level is None or level != row["level"]:
                raise ChartError(
                    f"{code}: level {row['level']!r} does not match a {len(code)}-digit code"
                )
            raw_type = row["type"] or None
            if (level == "account") != (raw_type is not None):
                raise ChartError(f"{code}: only balance accounts have a type")
            if raw_type not in (None, "A", "P", "AP"):
                raise ChartError(f"{code}: unknown type {raw_type!r}")
            if code in entries:
                raise ChartError(f"{code}: duplicate code")
            entries[code] = ChartEntry(code, level, row["name"], raw_type)  # type: ignore[arg-type]
    for entry in entries.values():
        if entry.parent is not None and entry.parent not in entries:
            raise ChartError(f"{entry.code}: parent {entry.parent} is missing")
    return entries


def balance_accounts(chart: dict[str, ChartEntry]) -> dict[str, ChartEntry]:
    return {code: e for code, e in chart.items() if e.level == "account"}
