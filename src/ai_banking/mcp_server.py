"""The agent's tools as an MCP server (FR-9), for Claude Desktop or any MCP client.

    AI_BANKING_TOKEN=<token> python -m ai_banking.mcp_server        # stdio

The server acts as the user the token belongs to. The client is a language model too, so every
result is masked exactly as for our own agent. `submit_correction` only queues a draft for the
Chief Accountant; no tool here can post to the ledger.

The server starts even when the database is down (Claude Desktop launches it with the app,
often before Docker is up) and connects on the first tool call; until then every tool answers
with an error that says what to start.
"""

import contextlib
import os
import sys
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

import psycopg

from ai_banking.agent.tools import Toolbox
from ai_banking.config import get_settings
from ai_banking.core_client import CoreBankingClient
from ai_banking.corrections import CorrectionError, load_draft, request_approval
from ai_banking.ledger.chart import load_chart
from ai_banking.ledger.rules import load_register
from ai_banking.ledger.store import known_names
from ai_banking.llm.factory import ConfigError, make_answer_model, make_embedder
from ai_banking.llm.metered import db_recorder
from ai_banking.privacy import Masker
from ai_banking.rag.service import RagService
from ai_banking.users import User, authenticate

INSTRUCTIONS = (
    "Tools over the ledger and policies of BankB, a fictional bank. Violations come only from "
    "check_postings. Personal data is masked as labels such as [NAME_1]. Corrections are "
    "drafted with draft_correction and sent to the Chief Accountant with submit_correction; "
    "nothing here writes to the ledger."
)


def _given(args: dict[str, Any]) -> dict[str, Any]:
    """A tool's own arguments out of its locals(): the given values, not the closure."""
    return {
        k: v
        for k, v in args.items()
        if v is not None and isinstance(v, str | int | float | bool) and not k.startswith("_")
    }


DB_DOWN = (
    "bankb: the database is not reachable. Start Docker Desktop and run "
    "`docker compose up -d db core-banking` in the ai_banking folder, then call the tool again."
)
BAD_TOKEN = (
    "bankb: AI_BANKING_TOKEN is not a known token; make one with `python -m ai_banking.users add`"
)


class Unavailable(Exception):
    """The tools cannot run yet; the message says what to do."""


class DatabaseDown(Unavailable):
    def __init__(self) -> None:
        super().__init__(DB_DOWN)


class BadToken(Unavailable):
    def __init__(self) -> None:
        super().__init__(BAD_TOKEN)


class LazyToolbox:
    """Builds the toolbox on first use, so the server can start before the database."""

    def __init__(self, token: str, database_url: str | None = None) -> None:
        self.token = token
        self.database_url = database_url or get_settings().database_url
        self._box: Toolbox | None = None

    def __call__(self) -> Toolbox:
        if self._box is None:
            try:
                with psycopg.connect(self.database_url, connect_timeout=5) as conn:
                    user = authenticate(conn, self.token)
                if user is None:
                    raise BadToken()
                self._box = toolbox_for(user, self.database_url)
            except psycopg.OperationalError:
                raise DatabaseDown() from None
        return self._box


def build_server(source: Toolbox | Callable[[], Toolbox]) -> Any:
    from mcp.server.mcpserver import MCPServer

    get_box: Callable[[], Toolbox] = (lambda: source) if isinstance(source, Toolbox) else source
    server = MCPServer("bankb-accounting", instructions=INSTRUCTIONS)

    def run(name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            return get_box().run(name, args)
        except Unavailable as exc:
            return {"error": str(exc)}
        except psycopg.OperationalError:
            return {"error": DB_DOWN}

    @server.tool()
    def find_postings(
        posting_id: str | None = None,
        branch: str | None = None,
        date: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        account: str | None = None,
        family: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """List postings in a scope (one posting_id, or branch B01-B05, a date or a period, an
        account, an operation family), masked."""
        return run("find_postings", _given(locals()))

    @server.tool()
    def check_postings(
        posting_id: str | None = None,
        branch: str | None = None,
        date: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        account: str | None = None,
        family: str | None = None,
    ) -> dict[str, Any]:
        """Check every posting in a scope against the posting rules register; returns the
        violations found by deterministic code."""
        return run("check_postings", _given(locals()))

    @server.tool()
    def get_account(code: str) -> dict[str, Any]:
        """A chart-of-accounts entry and the operations that may use it."""
        return run("get_account", {"code": code})

    @server.tool()
    def search_policies(question: str, as_of: str | None = None) -> dict[str, Any]:
        """The five policy clauses most relevant to a question, in force on as_of
        (YYYY-MM-DD, default today)."""
        return run("search_policies", _given(locals()))

    @server.tool()
    def draft_correction(posting_id: str, note: str = "") -> dict[str, Any]:
        """Draft a red reversal and correct entry for a posting with a wrong correspondence
        (POL-024). Nothing is posted."""
        return run("draft_correction", {"posting_id": posting_id, "note": note})

    @server.tool()
    def submit_correction(draft_id: str) -> dict[str, Any]:
        """Send a draft to the Chief Accountant's approval queue. Posting happens only after
        the Chief Accountant approves it in the assistant."""
        try:
            box = get_box()
            with psycopg.connect(box.database_url) as conn:
                draft = request_approval(conn, draft_id, box.user, None)
        except (CorrectionError, PermissionError, Unavailable) as exc:
            return {"error": str(exc)}
        except psycopg.OperationalError:
            return {"error": DB_DOWN}
        return {"draft": draft.summary(), "next": "waiting for the Chief Accountant"}

    @server.tool()
    def correction_status(draft_id: str) -> dict[str, Any]:
        """Where a draft stands: draft, pending_approval, rejected or posted."""
        try:
            with psycopg.connect(get_box().database_url) as conn:
                return load_draft(conn, draft_id).summary()
        except (CorrectionError, Unavailable) as exc:
            return {"error": str(exc)}
        except psycopg.OperationalError:
            return {"error": DB_DOWN}

    return server


def toolbox_for(user: User, database_url: str | None = None) -> Toolbox:
    settings = get_settings()
    url = database_url or settings.database_url
    record = db_recorder(url)
    names = known_names(url)
    rag: RagService | None
    try:
        rag = RagService(
            url,
            make_embedder(settings),
            make_answer_model(settings),
            record,
            names=lambda: names,
        )
    except ConfigError:
        rag = None  # policy search needs the embedding key; the other tools work without it
    return Toolbox(
        database_url=url,
        core=CoreBankingClient(settings.core_banking_url),
        register=load_register(),
        chart=load_chart(),
        user=user,
        as_of=date.today(),
        masker=Masker(names),
        rag=rag,
        source="mcp",
        request_id=f"M{uuid.uuid4().hex[:12]}",  # one MCP session
    )


def main() -> None:
    token = os.environ.get("AI_BANKING_TOKEN", "")
    if not token:
        raise SystemExit(
            "bankb: set AI_BANKING_TOKEN to a token from `python -m ai_banking.users add`"
        )
    source = LazyToolbox(token)
    try:
        source()  # with the database up, a wrong token stops the server right away
    except BadToken as exc:
        raise SystemExit(str(exc)) from None
    except DatabaseDown:
        # Logged by Claude Desktop (stderr); the tools connect on their first call.
        print(
            "bankb: database not reachable yet; will connect on the first tool call",
            file=sys.stderr,
        )
    with contextlib.suppress(KeyboardInterrupt):  # Ctrl+C in a terminal: exit quietly
        build_server(source).run("stdio")


if __name__ == "__main__":
    main()
