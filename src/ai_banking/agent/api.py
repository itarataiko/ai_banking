"""The agent over HTTP: runs for accountants, approvals for the Chief Accountant."""

from contextlib import AbstractContextManager
from datetime import date
from functools import lru_cache
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from langgraph.checkpoint.base import BaseCheckpointSaver
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from ai_banking.agent.service import AgentService, RunResult
from ai_banking.auth import CurrentUser
from ai_banking.config import get_settings
from ai_banking.core_client import CoreBankingClient, CoreBankingError
from ai_banking.corrections import ApprovalDenied, CorrectionError, decide
from ai_banking.llm.base import LLMError
from ai_banking.llm.factory import ConfigError, make_agent_model, make_embedder
from ai_banking.llm.metered import MeteredChat, db_recorder
from ai_banking.rag.service import RagService
from ai_banking.users import User

router = APIRouter()


class RunRequest(BaseModel):
    request: str = Field(min_length=3, max_length=2000)
    as_of: date | None = None


class RunOut(BaseModel):
    thread_id: str
    status: str
    answer: str
    findings: list[dict[str, Any]]
    pending: dict[str, Any] | None


class Decision(BaseModel):
    approve: bool
    comment: str = Field(default="", max_length=1000)


class DecisionOut(BaseModel):
    draft: dict[str, Any]
    run: RunOut | None


def _postgres_saver(url: str) -> AbstractContextManager[BaseCheckpointSaver[Any]]:
    from langgraph.checkpoint.postgres import PostgresSaver

    return PostgresSaver.from_conn_string(url)


@lru_cache
def get_agent_service() -> AgentService:
    """The real service; tests override this dependency."""
    settings = get_settings()
    record = db_recorder(settings.database_url)
    secret = settings.core_banking_secret
    core = CoreBankingClient(
        settings.core_banking_url, secret=secret.get_secret_value() if secret else None
    )
    inner = make_agent_model(settings)
    try:
        embedder = make_embedder(settings)
    except ConfigError:
        embedder = None

    def rag_for(user: User) -> RagService | None:
        if embedder is None:
            return None
        return RagService(
            settings.database_url,
            embedder,
            inner,
            record,
            candidates=settings.rag_candidates,
            top_k=settings.rag_top_k,
        )

    return AgentService(
        database_url=settings.database_url,
        core=core,
        chat_for=lambda user: MeteredChat(inner, record, user.user_id, "agent"),
        checkpointer=lambda: _postgres_saver(settings.database_url),
        rag_for=rag_for,
        max_steps=settings.agent_max_steps,
    )


def _service() -> AgentService:
    try:
        return get_agent_service()
    except ConfigError as exc:
        raise HTTPException(503, f"the agent is not configured: {exc}") from exc


Service = Annotated[AgentService, Depends(_service)]


def _out(result: RunResult) -> RunOut:
    return RunOut(
        thread_id=result.thread_id,
        status=result.status,
        answer=result.answer,
        findings=result.findings,
        pending=result.pending,
    )


@router.post("/agent/runs", response_model=RunOut)
def start_run(body: RunRequest, user: CurrentUser, service: Service) -> RunOut:
    if user.role == "admin":
        raise HTTPException(403, "admins see logs and spend; they do not run the agent")
    try:
        result = service.start(user, body.request, body.as_of or date.today())
    except LLMError as exc:
        raise HTTPException(502, "the language model did not answer; try again") from exc
    except CoreBankingError as exc:
        raise HTTPException(502, f"core banking: {exc.detail}") from exc
    return _out(result)


@router.get("/agent/runs/{thread_id}", response_model=RunOut)
def get_run(thread_id: str, user: CurrentUser, service: Service) -> RunOut:
    result = service.get(thread_id)
    if result is None:
        raise HTTPException(404, "no such run")
    if result.user_id != user.user_id and user.role != "chief_accountant":
        raise HTTPException(403, "this run belongs to another user")
    return _out(result)


@router.get("/approvals")
def pending_approvals(user: CurrentUser, service: Service) -> list[dict[str, Any]]:
    if user.role != "chief_accountant":
        raise HTTPException(403, "only the Chief Accountant sees the approval queue")
    with (
        psycopg.connect(service.database_url) as conn,
        conn.cursor(row_factory=dict_row) as cur,
    ):
        return cur.execute(
            "SELECT draft_id, original_posting_id, note, created_by, created_at, corrections"
            " FROM correction_drafts WHERE status = 'pending_approval' ORDER BY created_at"
        ).fetchall()


@router.post("/approvals/{draft_id}", response_model=DecisionOut)
def decide_draft(draft_id: str, body: Decision, user: CurrentUser, service: Service) -> DecisionOut:
    try:
        with psycopg.connect(service.database_url) as conn:
            draft = decide(conn, service.core, draft_id, user, body.approve, body.comment)
    except ApprovalDenied as exc:
        raise HTTPException(403, str(exc)) from exc
    except CorrectionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except CoreBankingError as exc:
        raise HTTPException(502, f"core banking refused: {exc.detail}") from exc
    run = None
    if draft.thread_id:
        outcome = {
            "decision": draft.status,
            "by": user.user_id,
            "comment": body.comment,
            "posted_ids": draft.posted_ids or [],
        }
        run = _out(service.resume(draft.thread_id, outcome))
    return DecisionOut(draft=draft.summary(), run=run)
