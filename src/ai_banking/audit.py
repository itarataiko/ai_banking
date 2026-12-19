"""The audit journal (FR-12): who did what, when and with which data. Rows are only ever added.

    python -m ai_banking.audit verify        # checks the hash chain from the first row
    python -m ai_banking.audit tail -n 20    # the latest entries

The database refuses UPDATE, DELETE and TRUNCATE on audit_log (migration 0005). Each row also
stores the SHA-256 of the previous row's hash and its own content, so history edited with the
triggers switched off breaks the chain, and `verify` names the first row that no longer fits.

Details hold masked data only. Callers pass ids, counts and text already masked with the run's
labels; as a last line, `record` masks any IBAN, phone or tax number still left in them.
"""

import argparse
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from ai_banking.config import get_settings
from ai_banking.privacy import contains_personal_data, mask
from ai_banking.users import User

GENESIS = "0" * 64
LOCK_KEY = 0x41554449  # "AUDI": serializes appends so the chain stays a line


@dataclass(frozen=True)
class Actor:
    user_id: str
    role: str

    @staticmethod
    def of(user: User) -> "Actor":
        return Actor(user.user_id, user.role)


SYSTEM = Actor("system", "system")
ANONYMOUS = Actor("-", "-")


def _clean(value: Any) -> Any:
    """JSON-safe, and with any personal data that slipped through masked."""
    text = json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
    if contains_personal_data(text):
        text = mask(text).text
    return json.loads(text)


def digest(
    prev_hash: str,
    at: datetime,
    actor: str,
    role: str,
    action: str,
    subject: str,
    request_id: str | None,
    details: Any,
) -> str:
    body = json.dumps(
        [
            prev_hash,
            at.astimezone(UTC).isoformat(),
            actor,
            role,
            action,
            subject,
            request_id or "",
            details,
        ],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(body.encode()).hexdigest()


def record(
    conn: psycopg.Connection[Any],
    actor: Actor,
    action: str,
    subject: str = "",
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> int:
    """Append one entry in the caller's transaction, so it commits or rolls back with the action
    it describes."""
    clean = _clean(details or {})
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
    row = conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev = str(row[0]) if row else GENESIS
    at = datetime.now(UTC)
    h = digest(prev, at, actor.user_id, actor.role, action, subject, request_id, clean)
    new = conn.execute(
        "INSERT INTO audit_log (at, actor, role, action, subject, request_id, details,"
        " prev_hash, hash) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (at, actor.user_id, actor.role, action, subject, request_id, Jsonb(clean), prev, h),
    ).fetchone()
    assert new is not None
    return int(new[0])


def record_to(
    database_url: str,
    actor: Actor,
    action: str,
    subject: str = "",
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> int:
    """`record` in a transaction of its own."""
    with psycopg.connect(database_url) as conn:
        return record(conn, actor, action, subject, details, request_id)


@dataclass(frozen=True)
class Verification:
    ok: bool
    checked: int
    broken_at: int | None = None  # the first row whose hash does not fit


def verify(conn: psycopg.Connection[Any]) -> Verification:
    prev = GENESIS
    checked = 0
    with conn.cursor(name="audit_verify") as cur:
        cur.execute(
            "SELECT id, at, actor, role, action, subject, request_id, details, prev_hash, hash"
            " FROM audit_log ORDER BY id"
        )
        for row_id, at, actor, role, action, subject, request_id, details, prev_hash, h in cur:
            expected = digest(prev, at, actor, role, action, subject, request_id, details)
            if prev_hash != prev or h != expected:
                return Verification(False, checked, int(row_id))
            prev = h
            checked += 1
    return Verification(True, checked)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="The audit journal.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify", help="check the hash chain")
    tail = sub.add_parser("tail", help="print the latest entries")
    tail.add_argument("-n", type=int, default=20)
    args = parser.parse_args(argv)
    with psycopg.connect(get_settings().database_url) as conn:
        if args.command == "verify":
            result = verify(conn)
            if result.ok:
                print(f"ok: {result.checked} entries, chain intact")
            else:
                raise SystemExit(
                    f"broken at entry {result.broken_at} after {result.checked} good entries"
                )
        else:
            rows = conn.execute(
                "SELECT id, at, actor, action, subject, details FROM audit_log"
                " ORDER BY id DESC LIMIT %s",
                (args.n,),
            ).fetchall()
            for row in reversed(rows):
                print(row[0], row[1].isoformat(timespec="seconds"), row[2], row[3], row[4], row[5])


if __name__ == "__main__":
    main()
