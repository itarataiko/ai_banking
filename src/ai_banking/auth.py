"""Who is calling: a bearer token, checked against the users table."""

from typing import Annotated

import psycopg
from fastapi import Depends, Header, HTTPException

from ai_banking.config import get_settings
from ai_banking.users import User, authenticate


def current_user(authorization: Annotated[str | None, Header()] = None) -> User:
    """The real check; tests override this dependency with a fixed user."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "sign in: Authorization: Bearer <token>")
    with psycopg.connect(get_settings().database_url) as conn:
        user = authenticate(conn, authorization[7:].strip())
    if user is None:
        raise HTTPException(401, "unknown token")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
