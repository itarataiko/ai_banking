"""Users and roles. Each user signs in with a bearer token; only its SHA-256 is stored.

    python -m ai_banking.users add olena --employee E0201 --role accountant   # prints the token
    python -m ai_banking.users list

Roles (POL-029): an accountant asks, reviews and drafts; the chief accountant approves; an admin
sees spend and logs. A chief_accountant user must be an employee with that role in the ledger.
"""

import argparse
import hashlib
import secrets
from dataclasses import dataclass
from typing import Any, Literal

import psycopg

from ai_banking.config import get_settings

Role = Literal["accountant", "chief_accountant", "admin"]
ROLES: tuple[Role, ...] = ("accountant", "chief_accountant", "admin")


@dataclass(frozen=True)
class User:
    user_id: str
    employee_id: str
    role: Role


class UserError(ValueError):
    pass


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(conn: psycopg.Connection[Any], user_id: str, employee_id: str, role: Role) -> str:
    if role not in ROLES:
        raise UserError(f"unknown role {role!r}")
    row = conn.execute(
        "SELECT role FROM employees WHERE employee_id = %s", (employee_id,)
    ).fetchone()
    if row is None:
        raise UserError(f"no employee {employee_id}")
    if role == "chief_accountant" and row[0] != "chief_accountant":
        raise UserError(f"{employee_id} is not the Chief Accountant in the ledger")
    token = secrets.token_urlsafe(32)
    try:
        conn.execute(
            "INSERT INTO users (user_id, employee_id, role, token_hash) VALUES (%s, %s, %s, %s)",
            (user_id, employee_id, role, hash_token(token)),
        )
    except psycopg.errors.UniqueViolation as exc:
        raise UserError(f"user {user_id} exists") from exc
    return token


def authenticate(conn: psycopg.Connection[Any], token: str) -> User | None:
    row = conn.execute(
        "SELECT user_id, employee_id, role FROM users WHERE token_hash = %s",
        (hash_token(token),),
    ).fetchone()
    return User(str(row[0]), str(row[1]), row[2]) if row else None


def get_user(conn: psycopg.Connection[Any], user_id: str) -> User | None:
    row = conn.execute(
        "SELECT user_id, employee_id, role FROM users WHERE user_id = %s", (user_id,)
    ).fetchone()
    return User(str(row[0]), str(row[1]), row[2]) if row else None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Manage assistant users.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="create a user and print its token once")
    add.add_argument("user_id")
    add.add_argument("--employee", required=True)
    add.add_argument("--role", choices=ROLES, required=True)
    sub.add_parser("list")
    args = parser.parse_args(argv)
    with psycopg.connect(get_settings().database_url) as conn:
        if args.command == "add":
            token = create_user(conn, args.user_id, args.employee, args.role)
            print(f"created {args.user_id} ({args.role}); token, shown once:")
            print(token)
        else:
            for row in conn.execute(
                "SELECT user_id, employee_id, role, created_at FROM users ORDER BY user_id"
            ):
                print(*row)


if __name__ == "__main__":
    main()
