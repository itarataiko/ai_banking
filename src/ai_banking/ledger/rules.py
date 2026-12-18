"""The posting rules register (POL-003): allowed correspondences, required details, limits."""

import tomllib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from ai_banking.ledger.chart import balance_accounts, load_chart
from ai_banking.paths import DATA_DIR

FIELDS = ("document_number", "payment_purpose", "counterparty_name", "counterparty_iban")


@dataclass(frozen=True)
class Operation:
    code: str
    family: str
    debit: tuple[str, ...]
    credit: tuple[str, ...]
    required: tuple[str, ...]
    policy: str


@dataclass(frozen=True)
class Limit:
    operation: str
    threshold_uah: Decimal
    effective_from: date
    effective_to: date | None
    policy: str

    def applies_on(self, day: date) -> bool:
        return self.effective_from <= day and (
            self.effective_to is None or day <= self.effective_to
        )


class RulesError(ValueError):
    pass


@dataclass(frozen=True)
class Register:
    base_currency: str
    fx_rates: dict[str, Decimal]
    operations: dict[str, Operation]
    limits: tuple[Limit, ...]

    def operation(self, code: str) -> Operation:
        try:
            return self.operations[code]
        except KeyError:
            raise RulesError(f"unknown operation {code!r}") from None

    def limit_for(self, operation: str, day: date) -> Limit | None:
        found = [lim for lim in self.limits if lim.operation == operation and lim.applies_on(day)]
        if len(found) > 1:
            raise RulesError(f"{operation}: {len(found)} limits apply on {day}")
        return found[0] if found else None

    def to_uah(self, amount: Decimal, currency: str) -> Decimal:
        if currency == self.base_currency:
            return amount
        return amount * self.fx_rates[currency]


def load_register(path: Path = DATA_DIR / "posting_rules.toml") -> Register:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    accounts = balance_accounts(load_chart())
    operations: dict[str, Operation] = {}
    for item in raw["operations"]:
        op = Operation(
            code=item["code"],
            family=item["family"],
            debit=tuple(item["debit"]),
            credit=tuple(item["credit"]),
            required=tuple(item["required"]),
            policy=item["policy"],
        )
        if op.code in operations:
            raise RulesError(f"duplicate operation {op.code}")
        for account in op.debit + op.credit:
            if account not in accounts:
                raise RulesError(f"{op.code}: account {account} is not in the chart")
        for field in op.required:
            if field not in FIELDS:
                raise RulesError(f"{op.code}: unknown required field {field!r}")
        operations[op.code] = op
    limits = tuple(
        Limit(
            operation=item["operation"],
            threshold_uah=Decimal(str(item["threshold_uah"])),
            effective_from=item["effective_from"],
            effective_to=item.get("effective_to"),
            policy=item["policy"],
        )
        for item in raw["limits"]
    )
    for lim in limits:
        if lim.operation not in operations:
            raise RulesError(f"limit for unknown operation {lim.operation}")
    return Register(
        base_currency=raw["base_currency"],
        fx_rates={k: Decimal(str(v)) for k, v in raw["fx_rates"].items()},
        operations=operations,
        limits=limits,
    )
