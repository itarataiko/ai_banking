"""Per-user limits: requests per minute and model tokens per day (the spec's "Лимиты").

Both are counted in the database, so they hold across API instances: requests from the audit
journal, tokens from model_calls. A request over a limit gets HTTP 429 before any model is called.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg

from ai_banking.config import Settings
from ai_banking.users import User

# Audit actions that start model work; each counts as one request.
COUNTED = ("ask", "agent.run", "correction.approved", "correction.rejected")


@dataclass(frozen=True)
class Usage:
    requests_last_minute: int
    tokens_today: int
    daily_limit: int


class LimitExceeded(Exception):
    def __init__(self, kind: str, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


def daily_limit(conn: psycopg.Connection[Any], user: User, settings: Settings) -> int:
    row = conn.execute(
        "SELECT daily_token_limit FROM users WHERE user_id = %s", (user.user_id,)
    ).fetchone()
    return int(row[0]) if row and row[0] else settings.daily_token_limit


def usage(conn: psycopg.Connection[Any], user: User, settings: Settings) -> Usage:
    requests = conn.execute(
        "SELECT count(*) FROM audit_log WHERE actor = %s AND action = ANY(%s)"
        " AND at > now() - interval '60 seconds'",
        (user.user_id, list(COUNTED)),
    ).fetchone()
    tokens = conn.execute(
        "SELECT coalesce(sum(input_tokens + output_tokens), 0) FROM model_calls"
        " WHERE user_id = %s AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC')"
        " AT TIME ZONE 'UTC'",
        (user.user_id,),
    ).fetchone()
    return Usage(
        int(requests[0]) if requests else 0,
        int(tokens[0]) if tokens else 0,
        daily_limit(conn, user, settings),
    )


def check(conn: psycopg.Connection[Any], user: User, settings: Settings) -> Usage:
    """Raise LimitExceeded if this user may not start another request now."""
    used = usage(conn, user, settings)
    if used.requests_last_minute >= settings.requests_per_minute:
        raise LimitExceeded(
            "rate",
            f"too many requests: {settings.requests_per_minute} a minute; wait a minute",
            60,
        )
    if used.tokens_today >= used.daily_limit:
        now = datetime.now(UTC)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        raise LimitExceeded(
            "budget",
            f"today's budget of {used.daily_limit:,} model tokens is used up; it renews at"
            " 00:00 UTC",
            int((midnight - now).total_seconds()),
        )
    return used
