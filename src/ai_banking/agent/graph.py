"""The agent as a LangGraph state machine.

    agent ──> tool ──> agent ...
      │
      ├──> request_approval ──> await_approval (interrupt: the run pauses here) ──> agent
      └──> finish (code checks the findings)

The model picks the next tool in a JSON reply that matches ACTION_SCHEMA. Tools run in code.
`submit_correction` does not post: it marks the draft for approval and pauses the run with
`interrupt`; the Chief Accountant's decision, made through the API, resumes it. The model never
sees a tool that writes to the ledger.
"""

import json
from dataclasses import dataclass
from datetime import date
from typing import Any, TypedDict

import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from ai_banking.agent.prompts import ACTION_SCHEMA, AGENT_SYSTEM
from ai_banking.agent.tools import ARGS, SubmitCorrectionArgs, Toolbox
from ai_banking.core_client import CoreBankingClient
from ai_banking.corrections import CorrectionError, load_draft, request_approval
from ai_banking.ledger.chart import ChartEntry
from ai_banking.ledger.rules import Register
from ai_banking.llm.base import ChatModel
from ai_banking.privacy import Masker
from ai_banking.rag.answer import parse_json
from ai_banking.rag.prompts import ANGLE
from ai_banking.rag.service import RagService
from ai_banking.users import User

RESULT_CHARS = 8000  # a tool result longer than this is cut in the transcript
MAX_ERRORS = 3


class AgentState(TypedDict, total=False):
    request: str
    as_of: str
    user_id: str
    thread_id: str
    steps: list[dict[str, Any]]
    labels: dict[str, str]
    violations: dict[str, dict[str, str]]
    action: dict[str, Any] | None
    errors: int
    pending_draft: str | None
    final: dict[str, Any]


@dataclass
class Runtime:
    database_url: str
    core: CoreBankingClient
    register: Register
    chart: dict[str, ChartEntry]
    chat: ChatModel
    user: User
    names: list[str]
    rag: RagService | None = None
    max_steps: int = 8

    def toolbox(self, state: AgentState) -> Toolbox:
        return Toolbox(
            database_url=self.database_url,
            core=self.core,
            register=self.register,
            chart=self.chart,
            user=self.user,
            as_of=date.fromisoformat(state["as_of"]),
            masker=Masker(self.names, state.get("labels")),
            rag=self.rag,
            violations={k: dict(v) for k, v in (state.get("violations") or {}).items()},
            request_id=state.get("thread_id"),
        )


def render(state: AgentState) -> str:
    parts = [
        f"Request date: {state['as_of']}",
        f"<request>\n{state['request']}\n</request>",
    ]
    steps = state.get("steps") or []
    if steps:
        lines = []
        for i, s in enumerate(steps, start=1):
            result = json.dumps(s["result"], ensure_ascii=False)
            if len(result) > RESULT_CHARS:
                result = result[:RESULT_CHARS] + " ...(cut)"
            lines.append(
                f"{i}. {s['tool']} {json.dumps(s['arguments'], ensure_ascii=False)}\n"
                f"<tool_result>\n{result.replace('<', ANGLE)}\n</tool_result>"
            )
        parts.append("Steps so far:\n" + "\n".join(lines))
    parts.append("Decide the next step.")
    return "\n\n".join(parts)


def parse_action(text: str) -> tuple[dict[str, Any] | None, str]:
    data = parse_json(text)
    if data is None:
        return None, "the reply was not JSON"
    tool = data.get("tool")
    if tool != "finish" and tool not in ARGS:
        return None, f"unknown tool {tool!r}"
    raw = data.get("arguments") or "{}"
    try:
        arguments = json.loads(raw, strict=False) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return None, "arguments were not a JSON object"
    if not isinstance(arguments, dict):
        return None, "arguments were not a JSON object"
    findings = [f for f in data.get("findings") or [] if isinstance(f, dict)]
    return {
        "tool": tool,
        "arguments": arguments,
        "answer": str(data.get("answer") or ""),
        "findings": findings,
    }, ""


def build_graph(
    rt: Runtime, checkpointer: BaseCheckpointSaver[Any]
) -> CompiledStateGraph[AgentState, None, AgentState, AgentState]:
    def agent(state: AgentState) -> AgentState:
        reply = rt.chat.complete(AGENT_SYSTEM, render(state), schema=ACTION_SCHEMA, max_tokens=1500)
        action, error = parse_action(reply.text)
        if action is None:
            steps = [
                *(state.get("steps") or []),
                {"tool": "invalid_reply", "arguments": {}, "result": {"error": error}},
            ]
            return {"action": None, "errors": state.get("errors", 0) + 1, "steps": steps}
        return {"action": action}

    def route(state: AgentState) -> str:
        if len(state.get("steps") or []) >= rt.max_steps or state.get("errors", 0) >= MAX_ERRORS:
            return "finish"
        action = state.get("action")
        if action is None:
            return "agent"
        if action["tool"] == "finish":
            return "finish"
        if action["tool"] == "submit_correction":
            return "request_approval"
        return "tool"

    def tool(state: AgentState) -> AgentState:
        action = state["action"]
        assert action is not None
        box = rt.toolbox(state)
        result = box.run(action["tool"], action["arguments"])
        steps = [
            *(state.get("steps") or []),
            {"tool": action["tool"], "arguments": action["arguments"], "result": result},
        ]
        return {"steps": steps, "labels": box.masker.labels, "violations": box.violations}

    def ask_for_approval(state: AgentState) -> AgentState:
        action = state["action"]
        assert action is not None
        steps = list(state.get("steps") or [])
        try:
            args = SubmitCorrectionArgs.model_validate(action["arguments"])
            with psycopg.connect(rt.database_url) as conn:
                draft = load_draft(conn, args.draft_id)
                if draft.status == "draft":
                    request_approval(conn, args.draft_id, rt.user, state.get("thread_id"))
        except (ValueError, CorrectionError, PermissionError) as exc:
            steps.append(
                {
                    "tool": "submit_correction",
                    "arguments": action["arguments"],
                    "result": {"error": str(exc)},
                }
            )
            return {"steps": steps, "pending_draft": None}
        return {"pending_draft": args.draft_id}

    def route_after_request(state: AgentState) -> str:
        return "await_approval" if state.get("pending_draft") else "agent"

    def await_approval(state: AgentState) -> AgentState:
        draft_id = state["pending_draft"]
        with psycopg.connect(rt.database_url) as conn:
            summary = load_draft(conn, draft_id).summary() if draft_id else {}
        # The run stops here until the Chief Accountant decides through the API.
        outcome = interrupt({"draft_id": draft_id, "draft": summary})
        steps = [
            *(state.get("steps") or []),
            {"tool": "submit_correction", "arguments": {"draft_id": draft_id}, "result": outcome},
        ]
        return {"steps": steps, "pending_draft": None}

    def finish(state: AgentState) -> AgentState:
        action = state.get("action")
        masker = Masker(rt.names, state.get("labels"))
        violations = state.get("violations") or {}
        proposed = action["findings"] if action and action["tool"] == "finish" else []
        kept, dropped, seen = [], [], set()
        for f in proposed:
            key = (str(f.get("posting_id")), str(f.get("kind")))
            if key[1] in violations.get(key[0], {}) and key not in seen:
                seen.add(key)
                kept.append(
                    {
                        **f,
                        "explanation": masker.display(str(f.get("explanation", ""))),
                        "source": "agent",
                    }
                )
            else:
                dropped.append(f)
        added = [
            {
                "posting_id": pid,
                "kind": kind,
                "rule": rule,
                "source": "code",
                "explanation": "Found by check_postings; the agent's answer did not list it.",
            }
            for pid, kinds in violations.items()
            for kind, rule in kinds.items()
            if (pid, kind) not in seen
        ]
        if action and action["tool"] == "finish" and action["answer"]:
            # Names in full; IBANs, tax numbers and phones as their last four (POL-026, 3.2).
            answer = masker.display(action["answer"])
        else:
            answer = "The run stopped before the agent finished; the findings below come from code."
        final = {
            "answer": answer,
            "findings": sorted(kept + added, key=lambda f: (f["posting_id"], f["kind"])),
            "model_findings": [
                {"posting_id": str(f.get("posting_id")), "kind": str(f.get("kind"))}
                for f in proposed
            ],
            "dropped": dropped,
            "added_by_code": len(added),
            "steps": len(state.get("steps") or []),
        }
        return {"final": final}

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent)
    graph.add_node("tool", tool)
    graph.add_node("request_approval", ask_for_approval)
    graph.add_node("await_approval", await_approval)
    graph.add_node("finish", finish)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route, ["agent", "tool", "request_approval", "finish"])
    graph.add_edge("tool", "agent")
    graph.add_conditional_edges(
        "request_approval", route_after_request, ["await_approval", "agent"]
    )
    graph.add_edge("await_approval", "agent")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
