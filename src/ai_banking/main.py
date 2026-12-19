"""The API application. `create_app()` builds it; `app` is what uvicorn serves."""

from fastapi import FastAPI

from ai_banking import __version__
from ai_banking.agent.api import router as agent_router
from ai_banking.health import router as health_router
from ai_banking.rag.api import router as rag_router


def create_app() -> FastAPI:
    app = FastAPI(title="ai_banking", version=__version__)
    app.include_router(health_router)
    app.include_router(rag_router)
    app.include_router(agent_router)
    return app


app = create_app()
