"""Start, resume and read agent runs. One run is one LangGraph thread.

The request is masked before the model sees it, with the same labels the tools use for the run;
the thread id is the request id of every model call and journal row of the run.
"""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from ai_banking.agent.graph import AgentState, Runtime, build_graph
from ai_banking.core_client import CoreBankingClient
from ai_banking.ledger.chart import ChartEntry, load_chart
from ai_banking.ledger.rules import Register, load_register
from ai_banking.ledger.store import known_names
from ai_banking.llm.base import ChatModel
from ai_banking.privacy import Masker
from ai_banking.rag.service import RagService
from ai_banking.users import User, get_user

Checkpointer = Callable[[], AbstractContextManager[BaseCheckpointSaver[Any]]]


@dataclass(frozen=True)
class RunResult:
    thread_id: str
    status: str  # "done" or "awaiting_approval"
    user_id: str
    answer: str = ""
    request: str = ""  # as the user may see it (POL-026)
    as_of: str = ""
    findings: list[dict[str, Any]] = field(default_factory=list)
    pending: dict[str, Any] | None = None
    final: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentService:
    database_url: str
    core: CoreBankingClient
    chat_for: Callable[[User, str], ChatModel]  # (user, request id) -> a metered model
    checkpointer: Checkpointer
    rag_for: Callable[[User], RagService | None] = lambda _: None
    max_steps: int = 8
    register: Register = field(default_factory=load_register)
    chart: dict[str, ChartEntry] = field(default_factory=load_chart)
    _names: list[str] | None = None

    def names(self) -> list[str]:
        if self._names is None:
            self._names = list(known_names(self.database_url))
        return self._names

    def _runtime(self, user: User, thread_id: str) -> Runtime:
        return Runtime(
            database_url=self.database_url,
            core=self.core,
            register=self.register,
            chart=self.chart,
            chat=self.chat_for(user, thread_id),
            user=user,
            names=self.names(),
            rag=self.rag_for(user),
            max_steps=self.max_steps,
        )

    def _result(self, thread_id: str, user_id: str, out: dict[str, Any]) -> RunResult:
        request = Masker(self.names(), out.get("labels")).display(out.get("request", ""))
        as_of = out.get("as_of", "")
        if out.get("__interrupt__"):
            pending = out["__interrupt__"][0].value
            return RunResult(
                thread_id,
                "awaiting_approval",
                user_id,
                request=request,
                as_of=as_of,
                pending=pending,
            )
        final = out.get("final") or {}
        return RunResult(
            thread_id,
            "done",
            user_id,
            final.get("answer", ""),
            request,
            as_of,
            final.get("findings", []),
            None,
            final,
        )

    @staticmethod
    def new_thread_id() -> str:
        return f"T{uuid.uuid4().hex[:12]}"

    def mask_request(self, request: str) -> tuple[str, dict[str, str]]:
        masker = Masker(self.names())
        return masker.text(request), masker.labels

    def start(
        self, user: User, request: str, as_of: date, thread_id: str | None = None
    ) -> RunResult:
        thread_id = thread_id or self.new_thread_id()
        config: Any = {"configurable": {"thread_id": thread_id}}
        masked, labels = self.mask_request(request)
        state: AgentState = {
            "request": masked,
            "as_of": as_of.isoformat(),
            "user_id": user.user_id,
            "thread_id": thread_id,
            "steps": [],
            "labels": labels,
            "violations": {},
            "errors": 0,
        }
        with self.checkpointer() as saver:
            out = build_graph(self._runtime(user, thread_id), saver).invoke(state, config)
        return self._result(thread_id, user.user_id, out)

    def owner(self, thread_id: str) -> str | None:
        config: Any = {"configurable": {"thread_id": thread_id}}
        with self.checkpointer() as saver:
            snapshot = build_graph(self._dummy_runtime(), saver).get_state(config)
        values = snapshot.values or {}
        return values.get("user_id")

    def user_by_id(self, user_id: str) -> User:
        with psycopg.connect(self.database_url) as conn:
            user = get_user(conn, user_id)
        return user or User(user_id, "", "accountant")

    def _dummy_runtime(self) -> Runtime:
        return Runtime(
            self.database_url,
            self.core,
            self.register,
            self.chart,
            self.chat_for(User("system", "", "accountant"), ""),
            User("system", "", "accountant"),
            [],
        )

    def resume(self, thread_id: str, outcome: dict[str, Any]) -> RunResult:
        owner = self.owner(thread_id)
        if owner is None:
            raise KeyError(thread_id)
        config: Any = {"configurable": {"thread_id": thread_id}}
        with self.checkpointer() as saver:
            graph = build_graph(self._runtime(self.user_by_id(owner), thread_id), saver)
            out = graph.invoke(Command(resume=outcome), config)
        return self._result(thread_id, owner, out)

    def steps(self, thread_id: str) -> list[dict[str, Any]]:
        """The run's tool calls as the model saw them (masked), for evaluations."""
        config: Any = {"configurable": {"thread_id": thread_id}}
        with self.checkpointer() as saver:
            snapshot = build_graph(self._dummy_runtime(), saver).get_state(config)
        return list((snapshot.values or {}).get("steps") or [])

    def get(self, thread_id: str) -> RunResult | None:
        config: Any = {"configurable": {"thread_id": thread_id}}
        with self.checkpointer() as saver:
            snapshot = build_graph(self._dummy_runtime(), saver).get_state(config)
        values = snapshot.values or {}
        if not values:
            return None
        user_id = values.get("user_id", "")
        request = Masker(self.names(), values.get("labels")).display(values.get("request", ""))
        as_of = values.get("as_of", "")
        if snapshot.interrupts:
            return RunResult(
                thread_id,
                "awaiting_approval",
                user_id,
                request=request,
                as_of=as_of,
                pending=snapshot.interrupts[0].value,
            )
        final = values.get("final") or {}
        return RunResult(
            thread_id,
            "done",
            user_id,
            final.get("answer", ""),
            request,
            as_of,
            final.get("findings", []),
            None,
            final,
        )
