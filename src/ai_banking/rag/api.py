"""POST /ask: a question about the policies, answered with citations; GET /policies/...: the text
of a cited clause, so the reader can check the answer against the source."""

import uuid
from datetime import date
from functools import lru_cache
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ai_banking import audit
from ai_banking.auth import Limited, Staff
from ai_banking.config import get_settings
from ai_banking.db import Database
from ai_banking.ledger.store import known_names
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
    request_id: str
    answer: str
    refused: bool
    citations: list[CitationOut]
    as_of: date
    cost_usd: float
    latency_ms: int


class ClauseOut(BaseModel):
    doc_id: str
    version: int
    title: str
    sections: list[str]
    heading: str
    content: str
    effective_from: date
    effective_to: date | None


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
        names=lambda: known_names(settings.database_url),
    )


def _service() -> RagService:
    try:
        return get_rag_service()
    except ConfigError as exc:
        raise HTTPException(503, f"the assistant is not configured: {exc}") from exc


@router.post("/ask", response_model=AskResponse)
def ask(
    request: AskRequest,
    user: Limited,  # first: who is asking is checked before anything else is looked at
    service: Annotated[RagService, Depends(_service)],
) -> AskResponse:
    as_of = request.as_of or date.today()
    request_id = f"Q{uuid.uuid4().hex[:12]}"
    actor = audit.Actor.of(user)
    try:
        result = service.ask(request.question, as_of, user.user_id, request_id=request_id)
    except (LLMError, IndexMismatchError) as exc:
        audit.record_to(
            service.database_url,
            actor,
            "ask",
            request_id,
            {"as_of": as_of.isoformat(), "error": type(exc).__name__},
            request_id,
        )
        if isinstance(exc, LLMError):
            raise HTTPException(502, "the language model did not answer; try again") from exc
        raise HTTPException(503, str(exc)) from exc
    draft = result.draft
    citations = [
        CitationOut(doc_id=c.doc_id, version=c.version, sections=list(c.sections), title=c.title)
        for c in draft.citations
    ]
    audit.record_to(
        service.database_url,
        actor,
        "ask",
        request_id,
        {
            "question": result.masked_question,
            "as_of": as_of.isoformat(),
            "refused": draft.refused,
            "citations": [c.label() for c in draft.citations],
            "cost_usd": str(result.cost_usd),
            "latency_ms": result.latency_ms,
        },
        request_id,
    )
    return AskResponse(
        request_id=request_id,
        answer=draft.text,
        refused=draft.refused,
        citations=citations,
        as_of=as_of,
        cost_usd=float(result.cost_usd),
        latency_ms=result.latency_ms,
    )


@router.get("/policies/{doc_id}/{version}", response_model=list[ClauseOut])
def clause_text(
    doc_id: str,
    version: int,
    user: Staff,
    db: Database,
    sections: Annotated[str, Query(description="comma-separated, e.g. 2.3,2.4")] = "",
) -> list[ClauseOut]:
    """The indexed text of the cited sections (or the whole version when none are given)."""
    wanted = [s.strip() for s in sections.split(",") if s.strip()]
    with psycopg.connect(db) as conn:
        rows: list[Any] = conn.execute(
            "SELECT DISTINCT ON (sections) doc_id, version, title, sections, heading, content,"
            " effective_from, effective_to FROM chunks"
            " WHERE doc_id = %s AND version = %s AND (cardinality(%s::text[]) = 0"
            " OR sections && %s::text[])"
            " ORDER BY sections, chunking",
            (doc_id, version, wanted, wanted),
        ).fetchall()
    if not rows:
        raise HTTPException(404, f"no indexed text for {doc_id} v{version}")
    clauses = [
        ClauseOut(
            doc_id=r[0],
            version=r[1],
            title=r[2],
            sections=list(r[3]),
            heading=r[4],
            content=r[5],
            effective_from=r[6],
            effective_to=r[7],
        )
        for r in rows
    ]
    return sorted(clauses, key=lambda c: [int(x) for x in c.sections[0].split(".") if x.isdigit()])
