"""The agent over HTTP: runs for accountants, approvals for the Chief Accountant.

Every run and decision is written to the audit journal; starting one counts against the user's
limits (auth.py). Personal data in responses is shown as POL-026 allows: names in full, IBANs,
tax numbers and phones as their last four characters.
"""

from contextlib import AbstractContextManager
from datetime import date
from functools import lru_cache
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from langgraph.checkpoint.base import BaseCheckpointSaver
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from ai_banking import audit
from ai_banking.agent.service import AgentService, RunResult
from ai_banking.auth import Chief, Limited, LimitedChief, Staff
from ai_banking.config import get_settings
from ai_banking.core_client import CoreBankingClient, CoreBankingError
from ai_banking.corrections import ApprovalDenied, CorrectionError, decide, load_draft
from ai_banking.ledger.store import known_names
from ai_banking.llm.base import LLMError
from ai_banking.llm.factory import ConfigError, make_agent_model, make_embedder
from ai_banking.llm.metered import MeteredChat, db_recorder
from ai_banking.privacy import for_display
from ai_banking.rag.service import RagService
from ai_banking.users import User

router = APIRouter()


class RunRequest(BaseModel):
    request: str = Field(min_length=3, max_length=2000)
    as_of: date | None = None


class RunOut(BaseModel):
    thread_id: str
    status: str
    request: str
    as_of: str
    answer: str
    findings: list[dict[str, Any]]
    pending: dict[str, Any] | None


class RunListItem(BaseModel):
    thread_id: str
    started_at: str
    request: str
    status: str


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
            names=lambda: known_names(settings.database_url),
        )

    return AgentService(
        database_url=settings.database_url,
        core=core,
        chat_for=lambda user, run: MeteredChat(inner, record, user.user_id, "agent", run),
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
        request=result.request,
        as_of=result.as_of,
        answer=result.answer,
        findings=result.findings,
        pending=result.pending,
    )


def _journal_result(service: AgentService, user: User, result: RunResult) -> None:
    details: dict[str, Any] = {"status": result.status}
    if result.status == "done":
        details |= {
            "findings": [f"{f['posting_id']}:{f['kind']}" for f in result.findings],
            "added_by_code": result.final.get("added_by_code", 0),
            "dropped": len(result.final.get("dropped", [])),
            "steps": result.final.get("steps", 0),
        }
    elif result.pending:
        details["draft_id"] = result.pending.get("draft_id")
    action = "agent.finished" if result.status == "done" else "agent.awaiting_approval"
    audit.record_to(
        service.database_url,
        audit.Actor.of(user),
        action,
        result.thread_id,
        details,
        result.thread_id,
    )


@router.post("/agent/runs", response_model=RunOut)
def start_run(body: RunRequest, user: Limited, service: Service) -> RunOut:
    thread_id = service.new_thread_id()
    as_of = body.as_of or date.today()
    masked, _ = service.mask_request(body.request)
    audit.record_to(
        service.database_url,
        audit.Actor.of(user),
        "agent.run",
        thread_id,
        {"request": masked, "as_of": as_of.isoformat()},
        thread_id,
    )
    try:
        result = service.start(user, body.request, as_of, thread_id)
    except (LLMError, CoreBankingError) as exc:
        audit.record_to(
            service.database_url,
            audit.Actor.of(user),
            "agent.failed",
            thread_id,
            {"error": type(exc).__name__},
            thread_id,
        )
        if isinstance(exc, LLMError):
            raise HTTPException(502, "the language model did not answer; try again") from exc
        raise HTTPException(502, f"core banking: {exc.detail}") from exc
    _journal_result(service, user, result)
    return _out(result)


@router.get("/agent/runs", response_model=list[RunListItem])
def list_runs(user: Staff, service: Service, limit: int = 30) -> list[RunListItem]:
    """The user's latest runs, newest first, with where each one stands."""
    with (
        psycopg.connect(service.database_url) as conn,
        conn.cursor(row_factory=dict_row) as cur,
    ):
        rows = cur.execute(
            """
            SELECT r.subject AS thread_id, r.at, r.details->>'request' AS request,
                   (SELECT e.action FROM audit_log e
                     WHERE e.subject = r.subject AND e.action IN
                           ('agent.finished', 'agent.awaiting_approval', 'agent.failed')
                     ORDER BY e.id DESC LIMIT 1) AS last
              FROM audit_log r
             WHERE r.action = 'agent.run' AND r.actor = %s
             ORDER BY r.id DESC LIMIT %s
            """,
            (user.user_id, min(max(limit, 1), 100)),
        ).fetchall()
    status = {
        "agent.finished": "done",
        "agent.awaiting_approval": "awaiting_approval",
        "agent.failed": "failed",
    }
    return [
        RunListItem(
            thread_id=r["thread_id"],
            started_at=r["at"].isoformat(),
            request=r["request"] or "",
            status=status.get(r["last"] or "", "running"),
        )
        for r in rows
    ]


@router.get("/agent/runs/{thread_id}", response_model=RunOut)
def get_run(thread_id: str, user: Staff, service: Service) -> RunOut:
    result = service.get(thread_id)
    if result is None:
        raise HTTPException(404, "no such run")
    if result.user_id != user.user_id and user.role != "chief_accountant":
        raise HTTPException(403, "this run belongs to another user")
    return _out(result)


def _entry(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "date": e["posting_date"],
        "debit": e["debit_account"],
        "credit": e["credit_account"],
        "amount": e["amount"],
        "currency": e["currency"],
        "operation": e["operation"],
        "purpose": for_display(e.get("payment_purpose") or ""),
    }


@router.get("/approvals")
def pending_approvals(user: Chief, service: Service) -> list[dict[str, Any]]:
    """Drafts waiting for the Chief Accountant, with the posting they correct."""
    with (
        psycopg.connect(service.database_url) as conn,
        conn.cursor(row_factory=dict_row) as cur,
    ):
        rows = cur.execute(
            "SELECT draft_id, original_posting_id, note, created_by, created_at, thread_id,"
            " reversal, corrections FROM correction_drafts WHERE status = 'pending_approval'"
            " ORDER BY created_at"
        ).fetchall()
    out = []
    for r in rows:
        try:
            p = service.core.posting(r["original_posting_id"])
            original: dict[str, Any] | None = {
                "posting_id": p.posting_id,
                "date": p.posting_date.isoformat(),
                "branch": p.branch,
                "document_number": p.document_number,
                "operation": p.operation,
                "debit": p.debit_account,
                "credit": p.credit_account,
                "amount": str(p.amount),
                "currency": p.currency,
                "counterparty": p.counterparty_name,
                "iban": for_display(p.counterparty_iban or ""),
                "purpose": for_display(p.payment_purpose or ""),
                "created_by": p.created_by,
            }
        except CoreBankingError:
            original = None
        out.append(
            {
                "draft_id": r["draft_id"],
                "original_posting_id": r["original_posting_id"],
                "note": for_display(r["note"]),
                "created_by": r["created_by"],
                "created_at": r["created_at"].isoformat(),
                "thread_id": r["thread_id"],
                "original": original,
                "reversal": _entry(r["reversal"]),
                "corrections": [_entry(c) for c in r["corrections"]],
                "self_authored": r["created_by"] == user.user_id,
            }
        )
    return out


@router.post("/approvals/{draft_id}", response_model=DecisionOut)
def decide_draft(
    draft_id: str, body: Decision, user: LimitedChief, service: Service
) -> DecisionOut:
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
        result = service.resume(draft.thread_id, outcome)
        owner = service.user_by_id(result.user_id)
        _journal_result(service, owner, result)
        run = _out(result)
    return DecisionOut(draft=draft.summary(), run=run)


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: str, user: Staff, service: Service) -> dict[str, Any]:
    with psycopg.connect(service.database_url) as conn:
        try:
            draft = load_draft(conn, draft_id)
        except CorrectionError as exc:
            raise HTTPException(404, str(exc)) from exc
    if draft.created_by != user.user_id and user.role != "chief_accountant":
        raise HTTPException(403, "this draft belongs to another user")
    return draft.summary()
