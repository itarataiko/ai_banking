"""POST /ask: a question about the policies, answered with citations."""

from datetime import date
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from ai_banking.config import get_settings
from ai_banking.llm.base import LLMError
from ai_banking.llm.factory import ConfigError, make_answer_model, make_embedder
from ai_banking.llm.metered import db_recorder
from ai_banking.rag.retrieve import IndexMismatchError
from ai_banking.rag.service import RagService

router = APIRouter()


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    as_of: date | None = Field(default=None, description="answer for this date; default today")


class CitationOut(BaseModel):
    doc_id: str
    version: int
    sections: list[str]
    title: str


class AskResponse(BaseModel):
    answer: str
    refused: bool
    citations: list[CitationOut]
    as_of: date
    cost_usd: float
    latency_ms: int


@lru_cache
def get_rag_service() -> RagService:
    """The real service; tests override this dependency with fakes."""
    settings = get_settings()
    chat = make_answer_model(settings)
    return RagService(
        database_url=settings.database_url,
        embedder=make_embedder(settings),
        chat=chat,
        record=db_recorder(settings.database_url),
        reranker=chat if settings.rag_reranker == "llm" else None,
        candidates=settings.rag_candidates,
        top_k=settings.rag_top_k,
    )


def _service() -> RagService:
    try:
        return get_rag_service()
    except ConfigError as exc:
        raise HTTPException(503, f"the assistant is not configured: {exc}") from exc


@router.post("/ask", response_model=AskResponse)
def ask(
    request: AskRequest,
    service: Annotated[RagService, Depends(_service)],
    # Until sign-in arrives in stage 5, the caller names the user for metering.
    x_user_id: Annotated[str, Header(min_length=1, max_length=64)],
) -> AskResponse:
    as_of = request.as_of or date.today()
    try:
        result = service.ask(request.question, as_of, x_user_id)
    except LLMError as exc:
        raise HTTPException(502, "the language model did not answer; try again") from exc
    except IndexMismatchError as exc:
        raise HTTPException(503, str(exc)) from exc
    draft = result.draft
    return AskResponse(
        answer=draft.text,
        refused=draft.refused,
        citations=[
            CitationOut(
                doc_id=c.doc_id, version=c.version, sections=list(c.sections), title=c.title
            )
            for c in draft.citations
        ],
        as_of=as_of,
        cost_usd=float(result.cost_usd),
        latency_ms=result.latency_ms,
    )
