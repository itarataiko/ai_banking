"""GET /health: is the API up, can it reach PostgreSQL, is pgvector installed."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel

from ai_banking import __version__
from ai_banking.config import get_settings
from ai_banking.db import DbStatus, check_database

DbChecker = Callable[[], Awaitable[DbStatus]]

router = APIRouter()


def get_db_checker() -> DbChecker:
    """The real check; tests override this dependency with a fake."""
    settings = get_settings()

    async def checker() -> DbStatus:
        return await check_database(settings.database_url, settings.db_connect_timeout_s)

    return checker


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "unavailable"]
    pgvector: str | None


@router.get("/health", response_model=HealthResponse)
async def health(
    response: Response, check: Annotated[DbChecker, Depends(get_db_checker)]
) -> HealthResponse:
    db = await check()
    healthy = db.reachable and db.pgvector_version is not None
    if not healthy:
        # 503 so load balancers and `docker compose` health checks see the problem.
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if healthy else "degraded",
        version=__version__,
        database="ok" if db.reachable else "unavailable",
        pgvector=db.pgvector_version,
    )
