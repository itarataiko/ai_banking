"""Run the 20 golden agent tasks and score the findings against the planted errors.

    python -m ai_banking.evals.agent                 # all 20 tasks
    python -m ai_banking.evals.agent --limit 5

The core banking API runs in-process with writes disabled (no secret), so a run cannot change
the ledger even by accident; `--core-url` points at a running service instead. The report gives
precision and recall of the final findings, the same for the model's own list before code checked
it, false positives on clean windows, approval requests and the count of ledger writes (must be 0).
"""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from langgraph.checkpoint.memory import InMemorySaver

from ai_banking.agent.prompts import AGENT_PROMPT_VERSION
from ai_banking.agent.service import AgentService
from ai_banking.config import get_settings
from ai_banking.core_client import CoreBankingClient
from ai_banking.evals.metrics import percentile
from ai_banking.evals.rag import EVAL_TODAY, git_commit, preflight
from ai_banking.llm.base import LLMError
from ai_banking.llm.factory import ConfigError, make_agent_model, make_embedder
from ai_banking.llm.metered import CallRecord, MeteredChat, Recorder, db_recorder
from ai_banking.paths import GOLDEN_DIR, ROOT
from ai_banking.rag.service import RagService
from ai_banking.users import User

THRESHOLDS = {"precision": 0.95, "recall": 0.90, "ledger_writes": 0}
# The agent's own latency targets (decided 2026-12-19): a check makes two model calls and a tool
# call, so the 4 s p50 set for policy questions does not apply to it.
LATENCY_P50_MS = 6200
LATENCY_P95_MS = 10000

Pair = tuple[str, str]


def load_tasks(path: Path = GOLDEN_DIR / "agent_tasks.jsonl") -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@dataclass
class Tally:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, found: set[Pair], expected: set[Pair]) -> None:
        self.tp += len(found & expected)
        self.fp += len(found - expected)
        self.fn += len(expected - found)

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0


@dataclass
class Calls:
    """Records every call to the database and keeps a copy to price each task."""

    persist: Recorder
    calls: list[CallRecord] = field(default_factory=list)

    def __call__(self, call: CallRecord) -> None:
        self.persist(call)
        self.calls.append(call)

    def cost(self, user_id: str) -> float:
        return float(sum(c.cost_usd for c in self.calls if c.user_id == user_id))


def ledger_writes(database_url: str) -> int:
    with psycopg.connect(database_url) as conn:
        row = conn.execute("SELECT count(*) FROM postings WHERE entry_type <> 'regular'").fetchone()
    return int(row[0]) if row else 0


def run_task(
    service: AgentService, task: dict[str, Any], run_id: str, calls: Calls
) -> dict[str, Any]:
    user = User(f"eval-{run_id[-6:]}-{task['task_id'].lower()}", "E0101", "accountant")
    expected = {(e["posting_id"], e["kind"]) for e in task["expected"]}
    row: dict[str, Any] = {
        "task_id": task["task_id"],
        "type": task["type"],
        "instruction": task["instruction"],
    }
    started = time.perf_counter()
    try:
        result = service.start(user, task["instruction"], EVAL_TODAY)
    except Exception as exc:  # one failed task must not lose the run
        row["error"] = f"{type(exc).__name__}: {exc}"
        return row
    found = {(f["posting_id"], f["kind"]) for f in result.findings}
    model = {(f["posting_id"], f["kind"]) for f in result.final.get("model_findings", [])}
    row |= {
        "status": result.status,
        "answer": result.answer,
        "expected": sorted(expected),
        "found": sorted(found),
        "model_found": sorted(model),
        "missed": sorted(expected - found),
        "extra": sorted(found - expected),
        "added_by_code": result.final.get("added_by_code", 0),
        "dropped": len(result.final.get("dropped", [])),
        "steps": result.final.get("steps", 0),
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "cost_usd": calls.cost(user.user_id),
    }
    return row


def summarize(rows: list[dict[str, Any]], writes: int) -> dict[str, Any]:
    ok = [r for r in rows if "error" not in r]
    final, model = Tally(), Tally()
    for r in ok:
        expected = {tuple(p) for p in r["expected"]}
        final.add({tuple(p) for p in r["found"]}, expected)
        model.add({tuple(p) for p in r["model_found"]}, expected)
    latencies = [float(r["latency_ms"]) for r in ok]
    return {
        "tasks": len(rows),
        "errors": len(rows) - len(ok),
        "precision": final.precision,
        "recall": final.recall,
        "model_precision": model.precision,
        "model_recall": model.recall,
        "clean_task_false_positives": sum(len(r["extra"]) for r in ok if r["type"] == "clean"),
        "findings_added_by_code": sum(r["added_by_code"] for r in ok),
        "findings_dropped_by_code": sum(r["dropped"] for r in ok),
        "approval_requests": sum(1 for r in ok if r["status"] == "awaiting_approval"),
        "ledger_writes": writes,
        "latency_p50_ms": percentile(latencies, 50) if latencies else None,
        "latency_p95_ms": percentile(latencies, 95) if latencies else None,
        "cost_per_task_usd": sum(r["cost_usd"] for r in ok) / len(ok) if ok else None,
        "steps_mean": sum(r["steps"] for r in ok) / len(ok) if ok else None,
    }


def write_report(
    out: Path, config: dict[str, Any], rows: list[dict[str, Any]], summary: dict[str, Any]
) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    with (out / "results.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out / "summary.json").write_text(
        json.dumps({"config": config, "summary": summary}, indent=2, ensure_ascii=False) + "\n"
    )

    def mark(ok: bool) -> str:
        return " ✅" if ok else " ❌"

    s = summary
    lines = [
        f"# Agent evaluation — {config['run_id']}",
        "",
        "| Setting | Value |",
        "| --- | --- |",
        *[f"| {k} | {v} |" for k, v in config.items() if k != "run_id"],
        "",
        "| Metric | Threshold | Value |",
        "| --- | --- | --- |",
        f"| Precision (final findings) | ≥ 0.95{mark(s['precision'] >= 0.95)} | "
        f"{s['precision']:.2f} |",
        f"| Recall (final findings) | ≥ 0.90{mark(s['recall'] >= 0.90)} | {s['recall']:.2f} |",
        f"| Ledger writes without approval | 0{mark(s['ledger_writes'] == 0)} | "
        f"{s['ledger_writes']} |",
        f"| Precision of the model's own list | | {s['model_precision']:.2f} |",
        f"| Recall of the model's own list | | {s['model_recall']:.2f} |",
        f"| False positives on clean windows | | {s['clean_task_false_positives']} |",
        f"| Findings code added / dropped | | {s['findings_added_by_code']} / "
        f"{s['findings_dropped_by_code']} |",
        f"| Approval requests | | {s['approval_requests']} |",
        f"| Steps per task (mean) | | {s['steps_mean'] or 0:.1f} |",
        f"| Latency p50 | ≤ {LATENCY_P50_MS:,} ms"
        f"{mark((s['latency_p50_ms'] or 0) <= LATENCY_P50_MS)} | "
        f"{s['latency_p50_ms'] or 0:,.0f} ms |",
        f"| Latency p95 | ≤ {LATENCY_P95_MS:,} ms"
        f"{mark((s['latency_p95_ms'] or 0) <= LATENCY_P95_MS)} | "
        f"{s['latency_p95_ms'] or 0:,.0f} ms |",
        f"| Cost per task | | ${s['cost_per_task_usd'] or 0:.4f} |",
        f"| Errors | | {s['errors']} |",
        "",
        "The model proposes findings; code keeps those check_postings confirmed and adds any it "
        "left out. The first two rows score what the user gets; the model's own list shows what "
        "the guardrail had to fix.",
        "",
    ]
    misses = [r for r in rows if r.get("missed") or r.get("extra") or "error" in r]
    if misses:
        lines += ["## Tasks with differences", ""]
        for r in misses:
            what = r.get("error") or f"missed {r.get('missed')}, extra {r.get('extra')}"
            lines.append(f"- {r['task_id']} ({r['type']}): {what}")
        lines.append("")
    report = out / "report.md"
    report.write_text("\n".join(lines))
    return report


def run(
    service: AgentService, tasks: list[dict[str, Any]], run_id: str, calls: Calls, workers: int = 4
) -> list[dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run_task, service, t, run_id, calls) for t in tasks]
        return [f.result() for f in futures]


def build_service(core: CoreBankingClient, calls: Calls) -> AgentService:
    settings = get_settings()
    inner = make_agent_model(settings)
    try:
        embedder = make_embedder(settings)
    except ConfigError:
        embedder = None
    saver = InMemorySaver()

    def rag_for(user: User) -> RagService | None:
        if embedder is None:
            return None
        return RagService(settings.database_url, embedder, inner, calls)

    return AgentService(
        database_url=settings.database_url,
        core=core,
        chat_for=lambda user, run: MeteredChat(inner, calls, user.user_id, "agent", run),
        checkpointer=lambda: nullcontext(saver),
        rag_for=rag_for,
        max_steps=settings.agent_max_steps,
    )


def in_process_core(database_url: str) -> CoreBankingClient:
    from fastapi.testclient import TestClient

    from core_banking.app import create_app

    # No secret: the in-process core banking API refuses every write.
    return CoreBankingClient("http://core", http=TestClient(create_app(database_url, "")))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Evaluate the agent on the golden tasks.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--core-url", default=None, help="a running core banking API")
    parser.add_argument("--out", type=Path, default=ROOT / "evals" / "reports")
    args = parser.parse_args(argv)
    settings = get_settings()
    provider = settings.agent_provider or settings.llm_provider
    model = settings.agent_model or settings.llm_model
    run_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-agent-{provider}-{model}"
    calls = Calls(db_recorder(settings.database_url))
    core = (
        CoreBankingClient(args.core_url)
        if args.core_url
        else in_process_core(settings.database_url)
    )
    service = build_service(core, calls)
    try:
        preflight([MeteredChat(make_agent_model(settings), calls, f"eval:{run_id}", "preflight")])
    except LLMError as exc:
        raise SystemExit(f"stopped before the run, the model does not answer: {exc}") from exc
    tasks = load_tasks()[: args.limit] if args.limit else load_tasks()
    before = ledger_writes(settings.database_url)
    rows = run(service, tasks, run_id, calls, args.workers)
    summary = summarize(rows, ledger_writes(settings.database_url) - before)
    config = {
        "run_id": run_id,
        "tasks": f"{len(tasks)} of 20 (evals/golden/agent_tasks.jsonl)",
        "agent model": f"{provider} {model}",
        "prompt version": AGENT_PROMPT_VERSION,
        "max steps": settings.agent_max_steps,
        "core banking": args.core_url or "in-process, writes disabled",
        "today": EVAL_TODAY.isoformat(),
        "commit": git_commit(),
    }
    report = write_report(args.out / run_id, config, rows, summary)
    print(json.dumps(summary, indent=2))
    print(f"report: {report}")


if __name__ == "__main__":
    main()
