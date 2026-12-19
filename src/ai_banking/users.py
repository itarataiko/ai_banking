"""Users and roles. Each user signs in with a bearer token; only its SHA-256 is stored.

    python -m ai_banking.users add olena --employee E0301 --role accountant   # prints the token
    python -m ai_banking.users demo           # accountant, chief and admin for a demo
    python -m ai_banking.users token olena    # a new token; the old one stops working
    python -m ai_banking.users limit olena 500000   # tokens a day ("default" to clear)
    python -m ai_banking.users list

Roles (POL-029): an accountant asks, reviews and drafts; the chief accountant approves; an admin
sees spend and logs. A chief_accountant user must be an employee with that role in the ledger;
an admin is IT staff and needs no ledger employee.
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
    if role != "admin":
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


def new_token(conn: psycopg.Connection[Any], user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    done = conn.execute(
        "UPDATE users SET token_hash = %s WHERE user_id = %s", (hash_token(token), user_id)
    )
    if done.rowcount == 0:
        raise UserError(f"no user {user_id}")
    return token


# The demo cast: an accountant at Lviv, the Chief Accountant, and an admin from IT.
DEMO: tuple[tuple[str, str, Role], ...] = (
    ("accountant", "E0301", "accountant"),
    ("chief", "E0100", "chief_accountant"),
    ("admin", "IT-01", "admin"),
)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Manage assistant users.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="create a user and print its token once")
    add.add_argument("user_id")
    add.add_argument("--employee", required=True)
    add.add_argument("--role", choices=ROLES, required=True)
    sub.add_parser("demo", help="create the demo users that do not exist yet")
    token = sub.add_parser("token", help="issue a new token for a user")
    token.add_argument("user_id")
    limit = sub.add_parser("limit", help="set a user's daily token budget")
    limit.add_argument("user_id")
    limit.add_argument("tokens", help='a number, or "default"')
    sub.add_parser("list")
    args = parser.parse_args(argv)
    with psycopg.connect(get_settings().database_url) as conn:
        if args.command == "add":
            print(f"created {args.user_id} ({args.role}); token, shown once:")
            print(create_user(conn, args.user_id, args.employee, args.role))
        elif args.command == "demo":
            for user_id, employee, role in DEMO:
                if get_user(conn, user_id):
                    print(
                        f"{user_id}: exists (new token: python -m ai_banking.users token {user_id})"
                    )
                else:
                    print(f"{user_id} ({role}): {create_user(conn, user_id, employee, role)}")
        elif args.command == "token":
            print(f"new token for {args.user_id}, shown once:")
            print(new_token(conn, args.user_id))
        elif args.command == "limit":
            value = None if args.tokens == "default" else int(args.tokens)
            conn.execute(
                "UPDATE users SET daily_token_limit = %s WHERE user_id = %s",
                (value, args.user_id),
            )
            print(f"{args.user_id}: {value or 'default'} tokens a day")
        else:
            for row in conn.execute(
                "SELECT user_id, employee_id, role, daily_token_limit, created_at FROM users"
                " ORDER BY user_id"
            ):
                print(*row)


if __name__ == "__main__":
    main()
