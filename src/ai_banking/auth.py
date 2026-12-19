"""Who is calling and what they may do: bearer tokens, roles (POL-029) and per-user limits.

Rights are checked here and in the code behind each endpoint, never in a prompt:
- accountant: asks, runs the agent, drafts corrections and sends them for approval;
- chief_accountant: the same, and decides on corrections drafted by someone else;
- admin: sees spend, the audit journal and quality reports; no access to the ledger or the model.
"""

from collections.abc import Callable
from typing import Annotated

import psycopg
from fastapi import Depends, Header, HTTPException

from ai_banking import audit
from ai_banking.config import get_settings
from ai_banking.db import Database
from ai_banking.limits import LimitExceeded, check
from ai_banking.users import Role, User, authenticate


def current_user(db: Database, authorization: Annotated[str | None, Header()] = None) -> User:
    """The real check; tests override this dependency with a fixed user."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "sign in: Authorization: Bearer <token>")
    with psycopg.connect(db) as conn:
        user = authenticate(conn, authorization[7:].strip())
        if user is None:
            audit.record(conn, audit.ANONYMOUS, "auth.failed", details={"reason": "unknown token"})
    if user is None:
        raise HTTPException(401, "unknown token")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_role(*roles: Role) -> Callable[[User], User]:
    def check_role(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(403, f"this needs the role {' or '.join(roles)}")
        return user

    return check_role


# Who works with the ledger and the model, and who sees the controls.
Staff = Annotated[User, Depends(require_role("accountant", "chief_accountant"))]
Chief = Annotated[User, Depends(require_role("chief_accountant"))]
Admin = Annotated[User, Depends(require_role("admin"))]


def within_limits(user: Staff, db: Database) -> User:
    """A staff user who may start model work now; HTTP 429 otherwise (see limits.py)."""
    with psycopg.connect(db) as conn:
        try:
            check(conn, user, get_settings())
        except LimitExceeded as exc:
            audit.record(conn, audit.Actor.of(user), f"limit.{exc.kind}", details={"why": str(exc)})
            conn.commit()
            raise HTTPException(
                429, str(exc), headers={"Retry-After": str(exc.retry_after)}
            ) from exc
    return user


Limited = Annotated[User, Depends(within_limits)]


def chief_within_limits(user: Chief, db: Database) -> User:
    return within_limits(user, db)


LimitedChief = Annotated[User, Depends(chief_within_limits)]
