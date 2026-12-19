"""The API application. `create_app()` builds it; `app` is what uvicorn serves."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ai_banking import __version__, audit
from ai_banking.admin import router as admin_router
from ai_banking.agent.api import router as agent_router
from ai_banking.db import database_url
from ai_banking.health import router as health_router
from ai_banking.privacy import PersonalDataBlocked
from ai_banking.rag.api import router as rag_router


def create_app() -> FastAPI:
    app = FastAPI(title="ai_banking", version=__version__)
    app.include_router(health_router)
    app.include_router(rag_router)
    app.include_router(agent_router)
    app.include_router(admin_router)

    @app.exception_handler(PersonalDataBlocked)
    def blocked(request: Request, exc: PersonalDataBlocked) -> JSONResponse:
        # The last guard fired: something reached a model request unmasked. Nothing was sent;
        # the journal keeps the fact (never the data) for the admin.
        db = request.app.dependency_overrides.get(database_url, database_url)()
        audit.record_to(
            db, audit.SYSTEM, "privacy.blocked", request.url.path, {"method": request.method}
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "stopped: the request would have sent personal data to the model"},
        )

    return app


app = create_app()
