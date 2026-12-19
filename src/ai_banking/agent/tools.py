"""The agent's tools, shared with the MCP server.

Everything a tool returns to a model is masked: names, IBANs, tax numbers and phones become
labels. Whether a posting breaks a rule is decided here, by `check_postings`, never by a model.
Every call is written to the audit journal with its arguments and a summary of the result.
"""

import datetime as dt
import json
from dataclasses import dataclass, field
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, Field

from ai_banking import audit
from ai_banking.core_client import CoreBankingClient, CoreBankingError
from ai_banking.corrections import create_draft
from ai_banking.ledger.chart import ChartEntry
from ai_banking.ledger.check import Posting, check_posting
from ai_banking.ledger.rules import Register
from ai_banking.privacy import Masker
from ai_banking.rag.service import RagService
from ai_banking.users import User
from core_banking.schemas import PostingOut

Family = Literal[
    "cash", "transfers", "interbranch", "cards", "fees", "deposits", "loans", "payroll", "expenses"
]


class Scope(BaseModel):
    """Which postings: one posting by id, or any combination of branch, one day or a period,
    account, family."""

    posting_id: str | None = Field(default=None, pattern=r"^P\d{7}$")
    branch: str | None = Field(default=None, pattern=r"^B0[1-5]$")
    date: dt.date | None = None
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    account: str | None = Field(default=None, pattern=r"^\d{4}$")
    family: Family | None = None


class FindPostingsArgs(Scope):
    limit: int = Field(default=100, ge=1, le=200)


class CheckPostingsArgs(Scope):
    pass


class GetAccountArgs(BaseModel):
    code: str = Field(pattern=r"^\d{1,4}$")


class SearchPoliciesArgs(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    as_of: dt.date | None = None


class DraftCorrectionArgs(BaseModel):
    posting_id: str = Field(pattern=r"^P\d{7}$")
    note: str = Field(default="", max_length=500)


class SubmitCorrectionArgs(BaseModel):
    draft_id: str = Field(pattern=r"^D[0-9a-f]{10}$")


ARGS: dict[str, type[BaseModel]] = {
    "find_postings": FindPostingsArgs,
    "check_postings": CheckPostingsArgs,
    "get_account": GetAccountArgs,
    "search_policies": SearchPoliciesArgs,
    "draft_correction": DraftCorrectionArgs,
    "submit_correction": SubmitCorrectionArgs,
}

DESCRIPTIONS = {
    "find_postings": "List postings in a scope (masked), up to `limit`.",
    "check_postings": (
        "Check every posting in a scope against the posting rules register. Returns the "
        "violations found by deterministic code; this is the only source of violations."
    ),
    "get_account": "A chart-of-accounts entry and the operations that may use it.",
    "search_policies": "The five policy clauses most relevant to a question, in force on as_of.",
    "draft_correction": (
        "Draft a red reversal and correct entry for a posting with a wrong correspondence "
        "(POL-024). Nothing is posted."
    ),
    "submit_correction": (
        "Send a draft to the Chief Accountant for approval. Use only when the user asked to "
        "submit. The run pauses until the Chief Accountant decides."
    ),
}


def _type(spec: dict[str, Any]) -> str:
    options = spec.get("anyOf", [spec])
    first: dict[str, Any] = next((o for o in options if o.get("type") != "null"), {})
    if first.get("format") == "date":
        return "YYYY-MM-DD"
    if "enum" in first:
        return "|".join(first["enum"])
    return str(first.get("type", "any"))


def tool_catalog() -> str:
    lines = []
    for name, model in ARGS.items():
        props = model.model_json_schema().get("properties", {})
        args = ", ".join(f"{k}: {_type(v)}" for k, v in props.items())
        lines.append(f"- {name}({args}): {DESCRIPTIONS[name]}")
    return "\n".join(lines)


def to_posting(p: PostingOut) -> Posting:
    return Posting(
        posting_id=p.posting_id,
        posting_date=p.posting_date,
        branch=p.branch,
        document_number=p.document_number,
        operation=p.operation,
        debit_account=p.debit_account,
        credit_account=p.credit_account,
        amount=p.amount,
        currency=p.currency,
        payment_purpose=p.payment_purpose,
        counterparty_name=p.counterparty_name,
        counterparty_iban=p.counterparty_iban,
        created_by=p.created_by,
        approved_by=p.approved_by,
        entry_type=p.entry_type,
        corrects=p.corrects,
    )


@dataclass
class Toolbox:
    database_url: str
    core: CoreBankingClient
    register: Register
    chart: dict[str, ChartEntry]
    user: User
    as_of: dt.date
    masker: Masker
    rag: RagService | None = None
    # posting_id -> {kind: rule} found by check_postings during this run
    violations: dict[str, dict[str, str]] = field(default_factory=dict)
    source: str = "agent"  # or "mcp": who called, for the audit journal
    request_id: str | None = None  # the agent run, so journal rows and model calls line up

    def view(self, p: PostingOut) -> dict[str, Any]:
        m = self.masker
        return {
            "posting_id": p.posting_id,
            "date": p.posting_date.isoformat(),
            "branch": p.branch,
            "document_number": p.document_number or "MISSING",
            "operation": p.operation,
            "debit": p.debit_account,
            "credit": p.credit_account,
            "amount": str(p.amount),
            "currency": p.currency,
            "payment_purpose": m.text(p.payment_purpose),
            "counterparty_name": m.field("NAME", p.counterparty_name),
            "counterparty_iban": m.field("IBAN", p.counterparty_iban),
            "created_by": p.created_by,
            "approved_by": p.approved_by,
            "entry_type": p.entry_type,
            "corrects": p.corrects,
        }

    def _fetch(self, scope: Scope, limit: int) -> tuple[list[PostingOut], int, bool]:
        if scope.posting_id:
            try:
                one = self.core.posting(scope.posting_id)
            except CoreBankingError as exc:
                if exc.status == 404:
                    return [], 0, False
                raise
            return [one], 1, False
        found = self.core.postings(
            branch=scope.branch,
            day=scope.date,
            date_from=scope.date_from,
            date_to=scope.date_to,
            account=scope.account,
            family=scope.family,
            limit=limit,
        )
        return found.postings, found.total, found.truncated

    def find_postings(self, args: FindPostingsArgs) -> dict[str, Any]:
        postings, total, truncated = self._fetch(args, args.limit)
        return {
            "total": total,
            "shown": len(postings),
            "truncated": truncated,
            "postings": [self.view(p) for p in postings],
        }

    def check_postings(self, args: CheckPostingsArgs) -> dict[str, Any]:
        if not any(v is not None for v in args.model_dump().values()):
            return {"error": "give a scope: a branch, a date or period, an account or a family"}
        postings, total, truncated = self._fetch(args, 5000)
        corrected = {p.corrects for p in postings if p.corrects}
        found = []
        for p in postings:
            for v in check_posting(to_posting(p), self.register):
                self.violations.setdefault(p.posting_id, {})[v.kind] = v.rule
                found.append(
                    {
                        "posting_id": p.posting_id,
                        "kind": v.kind,
                        "rule": v.rule,
                        "detail": self.masker.text(v.detail),
                        "already_corrected": p.posting_id in corrected,
                        "posting": self.view(p),
                    }
                )
        return {
            "checked": total,
            "truncated": truncated,
            "violations": found,
            "note": "Postings not listed here follow the posting rules register.",
        }

    def get_account(self, args: GetAccountArgs) -> dict[str, Any]:
        entry = self.chart.get(args.code)
        if entry is None:
            return {"error": f"no account {args.code} in the chart"}
        parents = []
        code = entry.parent
        while code:
            parents.append(f"{code} {self.chart[code].name}")
            code = self.chart[code].parent
        used_by = [
            {"operation": op.code, "side": side, "policy": op.policy}
            for op in self.register.operations.values()
            for side, accounts in (("debit", op.debit), ("credit", op.credit))
            if args.code in accounts
        ]
        return {
            "code": entry.code,
            "name": entry.name,
            "type": entry.type,
            "level": entry.level,
            "parents": parents,
            "used_by": used_by,
        }

    def search_policies(self, args: SearchPoliciesArgs) -> dict[str, Any]:
        if self.rag is None:
            return {"error": "policy search is not configured"}
        _, sources, _, _ = self.rag.retrieve(
            self.masker.text(args.question),
            args.as_of or self.as_of,
            self.user.user_id,
            self.request_id,
        )
        return {
            "clauses": [
                {
                    "source": f"{h.doc_id} v{h.version}, {', '.join(h.sections)}",
                    "title": h.title,
                    "text": h.content,
                }
                for h in sources
            ]
        }

    def draft_correction(self, args: DraftCorrectionArgs) -> dict[str, Any]:
        from ai_banking.corrections import CorrectionError

        try:
            with psycopg.connect(self.database_url) as conn:
                draft = create_draft(
                    conn,
                    self.core,
                    self.register,
                    args.posting_id,
                    self.user,
                    args.note,
                    self.as_of,
                    self.request_id,
                )
        except (CorrectionError, CoreBankingError) as exc:
            return {"error": str(exc)}
        return {"draft": draft.summary(), "next": "submit_correction if the user asked to submit"}

    def run(self, name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
        result = self._run(name, raw_args)
        audit.record_to(
            self.database_url,
            audit.Actor.of(self.user),
            f"tool.{name}" if name in ARGS else "tool.unknown",
            self.request_id or "",
            {
                "source": self.source,
                "arguments": self.masker.text(
                    json.dumps(raw_args, ensure_ascii=False, default=str)
                ),
                "result": result_summary(name, result),
            },
            self.request_id,
        )
        return result

    def _run(self, name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
        model = ARGS.get(name)
        if model is None or name == "submit_correction":
            return {"error": f"unknown tool {name}"}
        try:
            args = model.model_validate(raw_args)
        except ValueError as exc:
            return {"error": f"bad arguments for {name}: {exc}"}
        method = getattr(self, name)
        try:
            result: dict[str, Any] = method(args)
        except CoreBankingError as exc:
            return {"error": f"core banking: {exc.detail}"}
        return result


def result_summary(name: str, result: dict[str, Any]) -> dict[str, Any]:
    """What the journal keeps of a tool result: ids and counts, not the postings themselves."""
    if "error" in result:
        return {"error": str(result["error"])[:300]}
    if name == "find_postings":
        return {
            "total": result["total"],
            "posting_ids": [p["posting_id"] for p in result["postings"]][:50],
        }
    if name == "check_postings":
        return {
            "checked": result["checked"],
            "violations": [f"{v['posting_id']}:{v['kind']}" for v in result["violations"]],
        }
    if name == "get_account":
        return {"code": result["code"]}
    if name == "search_policies":
        return {"clauses": [c["source"] for c in result["clauses"]]}
    if name == "draft_correction":
        return {"draft_id": result["draft"]["draft_id"]}
    return {}
