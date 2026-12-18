"""Synthetic customers, employees and counterparties. Every name, IBAN and tax number is invented.

Bank codes are fictional: 399999 is BankB, 390001-390020 are the other banks.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

BANKB_CODE = "399999"
OTHER_BANK_CODES = tuple(f"{390000 + i:06d}" for i in range(1, 21))

FIRST_NAMES_M = (
    "Andrii",
    "Bohdan",
    "Dmytro",
    "Ihor",
    "Maksym",
    "Mykola",
    "Oleh",
    "Oleksandr",
    "Pavlo",
    "Petro",
    "Roman",
    "Serhii",
    "Taras",
    "Vasyl",
    "Viktor",
    "Volodymyr",
    "Yurii",
    "Yaroslav",
)
FIRST_NAMES_F = (
    "Alina",
    "Anna",
    "Daryna",
    "Halyna",
    "Iryna",
    "Kateryna",
    "Khrystyna",
    "Larysa",
    "Mariia",
    "Nataliia",
    "Oksana",
    "Olena",
    "Sofiia",
    "Svitlana",
    "Tetiana",
    "Viktoriia",
    "Yuliia",
    "Zoriana",
)
# Surnames ending in -enko, -uk, -chuk and -ych do not change with gender.
LAST_NAMES = (
    "Bondarenko",
    "Boiko",
    "Hnatiuk",
    "Honchar",
    "Kovalenko",
    "Kovalchuk",
    "Kravchenko",
    "Kravchuk",
    "Lysenko",
    "Marchenko",
    "Melnyk",
    "Moroz",
    "Oliinyk",
    "Pavlenko",
    "Polishchuk",
    "Rudenko",
    "Savchenko",
    "Shevchuk",
    "Tkachenko",
    "Tkachuk",
    "Vasylenko",
    "Yurchenko",
    "Zinchenko",
    "Kostenko",
    "Fedoruk",
    "Danyliuk",
    "Prykhodko",
    "Sydorenko",
    "Levchenko",
)
BUSINESS_WORDS_A = (
    "Karpaty",
    "Dnipro",
    "Polissia",
    "Slobozhanshchyna",
    "Podillia",
    "Tavria",
    "Volyn",
    "Prut",
    "Sian",
    "Desna",
    "Horyzont",
    "Zernovyi",
    "Lan",
    "Stepovyi",
    "Kryla",
    "Sokil",
    "Yavir",
)
BUSINESS_WORDS_B = (
    "Trade",
    "Agro",
    "Logistics",
    "Build",
    "Foods",
    "Tech",
    "Pharm",
    "Textile",
    "Energy",
    "Print",
    "Auto",
    "Service",
    "Furniture",
    "Steel",
    "Media",
    "Optics",
    "Glass",
)
BUSINESS_FORMS = ("LLC", "LLC", "LLC", "PJSC", "PE")

Kind = Literal["individual", "business"]


def iban_check_digits(bank_code: str, account_19: str) -> str:
    """ISO 13616 check digits for a Ukrainian IBAN (letters U=30, A=10)."""
    rearranged = f"{bank_code}{account_19}301000"
    return f"{98 - int(rearranged) % 97:02d}"


def make_iban(bank_code: str, account_number: str) -> str:
    account_19 = account_number.rjust(19, "0")
    return f"UA{iban_check_digits(bank_code, account_19)}{bank_code}{account_19}"


def iban_is_valid(iban: str) -> bool:
    if len(iban) != 29 or not iban.startswith("UA") or not iban[2:].isdigit():
        return False
    rearranged = iban[4:] + "3010" + iban[2:4]
    return int(rearranged) % 97 == 1


_WEIGHTS = (1, 3, 7)


def account_check_digit(balance_account: str, sequence_9: str) -> str:
    """POL-002: the fifth digit of an analytical account checks the other thirteen."""
    digits = balance_account + sequence_9
    total = sum(int(d) * _WEIGHTS[i % 3] for i, d in enumerate(digits))
    return str(total % 10)


def make_account_number(balance_account: str, sequence: int) -> str:
    seq = f"{sequence:09d}"
    return f"{balance_account}{account_check_digit(balance_account, seq)}{seq}"


@dataclass(frozen=True)
class Customer:
    customer_id: str
    kind: Kind
    name: str
    tax_number: str  # 10 digits for individuals, 8-digit business code for businesses
    branch: str
    phone: str


@dataclass(frozen=True)
class Counterparty:
    name: str
    iban: str


@dataclass(frozen=True)
class Employee:
    employee_id: str
    name: str
    branch: str
    role: "Role"


def person_name(rng: random.Random) -> str:
    first = rng.choice(FIRST_NAMES_M + FIRST_NAMES_F)
    return f"{first} {rng.choice(LAST_NAMES)}"


def business_name(rng: random.Random) -> str:
    first, second = rng.choice(BUSINESS_WORDS_A), rng.choice(BUSINESS_WORDS_B)
    return f"{first} {second} {rng.choice(BUSINESS_FORMS)}"


def phone(rng: random.Random) -> str:
    return (
        f"+380 {rng.choice(('50', '63', '66', '67', '68', '73', '93', '95', '97', '98'))} "
        f"{rng.randint(100, 999)} {rng.randint(10, 99)} {rng.randint(10, 99)}"
    )


def make_customers(
    rng: random.Random, branches: list[str], individuals: int, businesses: int
) -> list[Customer]:
    customers: list[Customer] = []
    used_names: set[str] = set()
    used_tax: set[str] = set()

    def unique(gen: Callable[[], str], used: set[str]) -> str:
        while True:
            value = gen()
            if value not in used:
                used.add(value)
                return value

    for i in range(individuals):
        customers.append(
            Customer(
                customer_id=f"C{i + 1:05d}",
                kind="individual",
                name=unique(lambda: person_name(rng), used_names),
                tax_number=unique(lambda: f"{rng.randint(2000000000, 3999999999)}", used_tax),
                branch=rng.choice(branches),
                phone=phone(rng),
            )
        )
    for i in range(businesses):
        customers.append(
            Customer(
                customer_id=f"C{individuals + i + 1:05d}",
                kind="business",
                name=unique(lambda: business_name(rng), used_names),
                tax_number=unique(lambda: f"{rng.randint(30000000, 44999999)}", used_tax),
                branch=rng.choice(branches),
                phone=phone(rng),
            )
        )
    return customers


def make_counterparties(rng: random.Random, n: int) -> list[Counterparty]:
    result: list[Counterparty] = []
    seen: set[str] = set()
    while len(result) < n:
        name = person_name(rng) if rng.random() < 0.4 else business_name(rng)
        if name in seen:
            continue
        seen.add(name)
        bank = rng.choice(OTHER_BANK_CODES)
        account = f"{rng.choice(('2600', '2620'))}{rng.randint(10**9, 10**10 - 1)}"
        result.append(Counterparty(name=name, iban=make_iban(bank, account)))
    return result


Role = Literal["accountant", "cashier", "cash_supervisor", "chief_accountant"]
BRANCH_STAFF: tuple[Role, ...] = (
    "accountant",
    "accountant",
    "accountant",
    "cashier",
    "cashier",
    "cash_supervisor",
)


def make_employees(rng: random.Random, branches: list[str]) -> list[Employee]:
    employees: list[Employee] = []
    for b in branches:
        n = int(b[1:])
        for k, role in enumerate(BRANCH_STAFF, start=1):
            employees.append(Employee(f"E{n:02d}{k:02d}", person_name(rng), b, role))
    employees.append(Employee("E0100", person_name(rng), branches[0], "chief_accountant"))
    return employees
