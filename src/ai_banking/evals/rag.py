"""Run the 60 golden questions through the assistant and write a report.

    python -m ai_banking.evals.rag --mode both          # no-RAG baseline and RAG, one report
    python -m ai_banking.evals.rag --mode rag --limit 12   # a quick stratified subset
    python -m ai_banking.evals.rag --mode retrieval     # search metrics only, no answers

Reports go to evals/reports/<run id>/: report.md, summary.json, results-<mode>.jsonl and
judge_review.csv (a 10% sample of the judge's verdicts for a person to check).
"""

import argparse
import csv
import json
import random
import subprocess
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

from ai_banking.config import Settings, get_settings
from ai_banking.evals.judge import JUDGE_VERSION, judge_correctness, judge_groundedness
from ai_banking.evals.metrics import (
    THRESHOLDS,
    Source,
    covered,
    fact_recall,
    passes,
    percentile,
    recall_at_k,
    reciprocal_rank,
)
from ai_banking.llm.base import ChatModel, LLMError
from ai_banking.llm.factory import make_answer_model, make_embedder, make_judge
from ai_banking.llm.metered import MeteredChat, Recorder, db_recorder
from ai_banking.llm.pricing import cost_usd
from ai_banking.paths import GOLDEN_DIR, ROOT
from ai_banking.rag.prompts import PROMPT_VERSION
from ai_banking.rag.retrieve import Hit
from ai_banking.rag.service import RagService

# "Today" for questions without a date, fixed so that runs on different days compare.
EVAL_TODAY = date(2026, 12, 18)
MODES = ("baseline", "rag")
# Stop when this many questions fail before any succeeds: the cause is almost always the provider
# (a key, a balance, a model name), and the remaining calls would fail the same way.
ABORT_AFTER = 5


class RunAborted(RuntimeError):
    pass


def preflight(models: Sequence[ChatModel]) -> None:
    """One tiny call per model before the run, so a bad key or an empty balance stops it at once."""
    for model in models:
        model.complete("Reply with the word OK.", "ping", max_tokens=16)


@dataclass(frozen=True)
class Question:
    question_id: str
    type: str
    question: str
    as_of: date
    answer: str
    sources: frozenset[Source]
    must_include: tuple[str, ...]

    @property
    def answerable(self) -> bool:
        return self.type != "unanswerable"


def load_questions(path: Path = GOLDEN_DIR / "questions.jsonl") -> list[Question]:
    result = []
    for line in path.read_text(encoding="utf-8").splitlines():
        q = json.loads(line)
        result.append(
            Question(
                question_id=q["question_id"],
                type=q["type"],
                question=q["question"],
                as_of=date.fromisoformat(q["as_of"]) if q["as_of"] else EVAL_TODAY,
                answer=q["answer"],
                sources=frozenset((s["doc_id"], s["version"], s["section"]) for s in q["sources"]),
                must_include=tuple(q["must_include"]),
            )
        )
    return result


def select(questions: list[Question], limit: int | None) -> list[Question]:
    """A subset that keeps the mix of question types (for quick runs in CI)."""
    if not limit or limit >= len(questions):
        return questions
    by_type: dict[str, list[Question]] = {}
    for q in questions:
        by_type.setdefault(q.type, []).append(q)
    picked: list[Question] = []
    for qs in by_type.values():
        share = max(1, round(limit * len(qs) / len(questions)))
        picked.extend(qs[:share])
    return sorted(picked, key=lambda q: q.question_id)[:limit]


def _hits(hits: list[Hit]) -> list[set[Source]]:
    return covered([(h.doc_id, h.version, h.sections) for h in hits])


def run_question(
    q: Question,
    mode: str,
    service: RagService,
    judge: ChatModel | None,
    user_id: str,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "question_id": q.question_id,
        "type": q.type,
        "question": q.question,
        "as_of": q.as_of.isoformat(),
        "reference": q.answer,
    }
    try:
        if mode == "retrieval":
            candidates, sources, completions, tokens = service.retrieve(
                q.question, q.as_of, user_id
            )
            row["cost_usd"] = float(
                cost_usd(service.embedder.model, tokens, 0)
                + sum(
                    (cost_usd(c.model, c.input_tokens, c.output_tokens) for c in completions),
                    Decimal(0),
                )
            )
        else:
            result = service.ask(q.question, q.as_of, user_id, use_sources=(mode == "rag"))
            candidates, sources = result.candidates, result.sources
            draft = result.draft
            row |= {
                "answer": draft.text,
                "refused": draft.refused,
                "override": draft.override,
                "citations": [c.label() for c in draft.citations],
                "invalid_citations": list(draft.invalid_citations),
                "latency_ms": result.latency_ms,
                "cost_usd": float(result.cost_usd),
            }
            if draft.override == "format_error":
                row["raw_reply"] = result.completions[-1].text[:2000]
        row["sources"] = [h.chunk_id for h in sources]
        row["candidates"] = [h.chunk_id for h in candidates]
        if q.answerable and mode != "baseline":
            ranked, fused = _hits(sources), _hits(candidates)
            row["recall_at_5"] = recall_at_k(set(q.sources), ranked, 5)
            row["hit_at_5"] = 1.0 if row["recall_at_5"] > 0 else 0.0
            row["rr"] = reciprocal_rank(set(q.sources), ranked)
            row["recall_at_5_fused"] = recall_at_k(set(q.sources), fused, 5)
            row["rr_fused"] = reciprocal_rank(set(q.sources), fused)
        if mode == "retrieval":
            return row

        if q.answerable:
            row["fact_recall"] = fact_recall(q.must_include, row["answer"])
            cited = {(c.doc_id, c.version, s) for c in result.draft.citations for s in c.sections}
            row["citation_hit"] = bool(cited & q.sources) if not row["refused"] else None
            if row["refused"]:
                row["correct"], row["judge_reason"] = False, "refused an answerable question"
            elif judge is not None:
                verdict = judge_correctness(
                    judge, q.question, row["as_of"], q.answer, list(q.must_include), row["answer"]
                )
                row["correct"], row["judge_reason"] = verdict.correct, verdict.reason
        else:
            row["correct"] = bool(row["refused"])
            row["judge_reason"] = "deterministic: refusal expected"
        if mode == "rag" and not row["refused"] and judge is not None:
            grounding = judge_groundedness(judge, sources, row["answer"])
            row["claims_total"] = len(grounding.claims)
            row["claims_supported"] = grounding.supported
            row["grounding_readable"] = grounding.readable
            row["unsupported_claims"] = [c for c, ok in grounding.claims if not ok]
    except Exception as exc:  # one failed question must not lose the whole run
        row["error"] = f"{type(exc).__name__}: {exc}"
    return row


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarize(rows: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    ok = [r for r in rows if "error" not in r]
    answerable = [r for r in ok if r["type"] != "unanswerable"]
    unanswerable = [r for r in ok if r["type"] == "unanswerable"]
    s: dict[str, Any] = {"questions": len(rows), "errors": len(rows) - len(ok)}
    if mode != "baseline":
        s["recall_at_5"] = _mean([r["recall_at_5"] for r in answerable])
        s["hit_at_5"] = _mean([r["hit_at_5"] for r in answerable])
        s["mrr"] = _mean([r["rr"] for r in answerable])
        s["recall_at_5_fused"] = _mean([r["recall_at_5_fused"] for r in answerable])
        s["mrr_fused"] = _mean([r["rr_fused"] for r in answerable])
    if mode == "retrieval":
        s["cost_per_request_usd"] = _mean([r["cost_usd"] for r in ok])
        return s
    s["correctness"] = _mean([1.0 if r.get("correct") else 0.0 for r in answerable])
    for t in ("standard", "version"):
        of_type = [r for r in answerable if r["type"] == t]
        s[f"correctness_{t}"] = _mean([1.0 if r.get("correct") else 0.0 for r in of_type])
    s["judge_unreadable"] = sum(1 for r in answerable if r.get("correct") is None)
    s["honest_refusal"] = _mean([1.0 if r["refused"] else 0.0 for r in unanswerable])
    s["false_refusal"] = _mean([1.0 if r["refused"] else 0.0 for r in answerable])
    s["fact_recall"] = _mean([r["fact_recall"] for r in answerable])
    hits = [r["citation_hit"] for r in answerable if r.get("citation_hit") is not None]
    s["citation_accuracy"] = _mean([1.0 if h else 0.0 for h in hits])
    if mode == "rag":
        grounded = [r for r in ok if r.get("claims_total")]
        total = sum(r["claims_total"] for r in grounded)
        s["groundedness"] = sum(r["claims_supported"] for r in grounded) / total if total else None
        s["overrides"] = sum(1 for r in ok if r.get("override"))
    latencies = [float(r["latency_ms"]) for r in ok]
    s["latency_p50_ms"] = percentile(latencies, 50) if latencies else None
    s["latency_p95_ms"] = percentile(latencies, 95) if latencies else None
    s["cost_per_request_usd"] = _mean([r["cost_usd"] for r in ok])
    return s


def _fmt(metric: str, value: float | None) -> str:
    if value is None:
        return "n/a"
    if metric.endswith("_ms"):
        return f"{value:,.0f} ms"
    if metric.endswith("_usd"):
        return f"${value:.4f}"
    if isinstance(value, int):
        return str(value)
    return f"{value:.2f}"


REPORT_ROWS = (
    ("recall_at_5", "Recall@5 (after reranking)"),
    ("recall_at_5_fused", "Recall@5 (hybrid search, before reranking)"),
    ("hit_at_5", "Questions with at least one cited clause in the top 5"),
    ("mrr", "MRR (after reranking)"),
    ("mrr_fused", "MRR (hybrid search, before reranking)"),
    ("groundedness", "Groundedness (claims supported by sources)"),
    ("correctness", "Correctness (judge)"),
    ("correctness_standard", "— standard questions"),
    ("correctness_version", "— version questions"),
    ("honest_refusal", "Honest refusal (unanswerable questions)"),
    ("false_refusal", "False refusal (answerable questions)"),
    ("fact_recall", "Key facts present in the answer"),
    ("citation_accuracy", "Answers citing an expected clause"),
    ("latency_p50_ms", "Latency p50"),
    ("latency_p95_ms", "Latency p95"),
    ("cost_per_request_usd", "Cost per request (answer path)"),
    ("overrides", "Answers code turned into refusals"),
    ("judge_unreadable", "Unreadable judge replies"),
    ("errors", "Errors"),
)


def write_report(
    out: Path,
    config: dict[str, Any],
    results: dict[str, tuple[list[dict[str, Any]], dict[str, Any]]],
) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    for mode, (rows, _) in results.items():
        with (out / f"results-{mode}.jsonl").open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary = {"config": config, "summaries": {m: s for m, (_, s) in results.items()}}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")

    modes = list(results)
    lines = [
        f"# RAG evaluation — {config['run_id']}",
        "",
        "| Setting | Value |",
        "| --- | --- |",
        *[f"| {k} | {v} |" for k, v in config.items() if k != "run_id"],
        "",
        "| Metric | Threshold | " + " | ".join(m.capitalize() for m in modes) + " |",
        "| --- | --- | " + " | ".join("---" for _ in modes) + " |",
    ]
    main = "rag" if "rag" in results else modes[-1]
    for key, label in REPORT_ROWS:
        values = [results[m][1].get(key) for m in modes]
        if all(v is None for v in values):
            continue
        threshold = ""
        if key in THRESHOLDS:
            direction, limit = THRESHOLDS[key]
            ok = passes(key, results[main][1].get(key))
            mark = "" if ok is None else (" ✅" if ok else " ❌")
            threshold = f"{direction} {_fmt(key, limit)}{mark}"
        lines.append(
            f"| {label} | {threshold} | " + " | ".join(_fmt(key, v) for v in values) + " |"
        )
    lines += ["", f"Marks compare the **{main}** column with the threshold.", ""]

    rows = results[main][0]
    misses = [r for r in rows if r.get("recall_at_5") is not None and r["recall_at_5"] < 1]
    wrong = [r for r in rows if "correct" in r and not r["correct"]]
    errors = [r for r in rows if "error" in r]
    if misses:
        lines += ["## Retrieval misses", ""]
        lines += [f"- {r['question_id']} ({r['type']}): {r['question']}" for r in misses]
        lines.append("")
    if wrong:
        lines += ["## Wrong answers", ""]
        lines += [f"- {r['question_id']} ({r['type']}): {r.get('judge_reason', '')}" for r in wrong]
        lines.append("")
    if errors:
        lines += ["## Errors", ""] + [f"- {r['question_id']}: {r['error']}" for r in errors]
        lines.append("")
    lines += [
        "## Judge review",
        "",
        "`judge_review.csv` holds a 10% sample of the judge's verdicts. Fill in `human_verdict`;",
        "the agreement rate goes into the next report.",
        "",
    ]
    report = out / "report.md"
    report.write_text("\n".join(lines))
    _write_judge_sample(out, results)
    return report


def _write_judge_sample(
    out: Path, results: dict[str, tuple[list[dict[str, Any]], dict[str, Any]]]
) -> None:
    judged = [
        (mode, r)
        for mode, (rows, _) in results.items()
        for r in rows
        if r.get("judge_reason")
        and not str(r["judge_reason"]).startswith(("deterministic", "refused"))
    ]
    if not judged:
        return
    rng = random.Random(7)
    sample = rng.sample(judged, max(1, round(len(judged) * 0.1)))
    with (out / "judge_review.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "mode",
                "question_id",
                "question",
                "reference",
                "answer",
                "judge_correct",
                "judge_reason",
                "human_verdict",
            ]
        )
        for mode, r in sorted(sample, key=lambda x: (x[0], x[1]["question_id"])):
            w.writerow(
                [
                    mode,
                    r["question_id"],
                    r["question"],
                    r["reference"],
                    r.get("answer"),
                    r.get("correct"),
                    r.get("judge_reason"),
                    "",
                ]
            )


def git_commit() -> str:
    """HEAD's short hash, with "-dirty" when tracked files differ from it, so a report run on
    uncommitted code does not claim a commit it was not made on."""

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=5, check=False
        )

    try:
        commit = git("rev-parse", "--short", "HEAD").stdout.strip()
        dirty = git("diff", "--quiet", "HEAD", "--").returncode == 1
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if not commit:
        return "unknown"
    return f"{commit}-dirty" if dirty else commit


def index_info(database_url: str) -> str:
    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT count(*), min(embedding_model), min(chunking) FROM chunks"
        ).fetchone()
    if not row or not row[0]:
        return "empty"
    return f"{row[0]} chunks, {row[1]}, chunking {row[2]}"


def run(
    modes: list[str],
    questions: list[Question],
    service: RagService,
    judge: ChatModel | None,
    *,
    run_id: str,
    workers: int = 4,
    progress: Callable[[str], None] = print,
) -> dict[str, tuple[list[dict[str, Any]], dict[str, Any]]]:
    results = {}
    for mode in modes:
        user_id = f"eval:{run_id}:{mode}"
        by_index: dict[int, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(run_question, q, mode, service, judge, user_id): i
                for i, q in enumerate(questions)
            }
            for future in as_completed(futures):
                row = future.result()
                by_index[futures[future]] = row
                failed = [r for r in by_index.values() if "error" in r]
                if len(failed) >= ABORT_AFTER and len(failed) == len(by_index):
                    for other in futures:
                        other.cancel()
                    raise RunAborted(
                        f"{mode}: the first {len(failed)} questions failed; first error:"
                        f" {failed[0]['error']}"
                    )
        rows = [by_index[i] for i in range(len(questions))]
        summary = summarize(rows, mode)
        progress(f"{mode}: " + ", ".join(f"{k}={v}" for k, v in summary.items() if v is not None))
        results[mode] = (rows, summary)
    return results


def build_service(settings: Settings, record: Recorder, reranker: str) -> RagService:
    chat = make_answer_model(settings)
    return RagService(
        database_url=settings.database_url,
        embedder=make_embedder(settings),
        chat=chat,
        record=record,
        reranker=chat if reranker == "llm" else None,
        candidates=settings.rag_candidates,
        top_k=settings.rag_top_k,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Evaluate answers to the golden questions.")
    parser.add_argument("--mode", choices=("both", "baseline", "rag", "retrieval"), default="both")
    parser.add_argument("--limit", type=int, default=None, help="a stratified subset")
    parser.add_argument("--reranker", choices=("llm", "none"), default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", type=Path, default=ROOT / "evals" / "reports")
    args = parser.parse_args(argv)

    settings = get_settings()
    reranker = args.reranker or settings.rag_reranker
    modes = list(MODES) if args.mode == "both" else [args.mode]
    run_id = (
        f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{args.mode}-{settings.llm_provider}"
        f"-{settings.llm_model}"
    )
    record = db_recorder(settings.database_url)
    service = build_service(settings, record, reranker)
    judge = (
        None
        if args.mode == "retrieval"
        else MeteredChat(make_judge(settings), record, f"eval:{run_id}", "eval_judge")
    )
    questions = select(load_questions(), args.limit)
    try:
        checks = [MeteredChat(service.chat, record, f"eval:{run_id}", "eval_preflight")]
        preflight(checks + ([judge] if judge else []))
    except LLMError as exc:
        raise SystemExit(f"stopped before the run, a model does not answer: {exc}") from exc
    config = {
        "run_id": run_id,
        "questions": f"{len(questions)} of 60 (evals/golden/questions.jsonl)",
        "answer model": f"{settings.llm_provider} {settings.llm_model}",
        "judge model": f"{settings.judge_provider} {settings.judge_model} ({JUDGE_VERSION})",
        "embedding model": service.embedder.model,
        "index": index_info(settings.database_url),
        "reranker": reranker,
        "candidates / top k": f"{settings.rag_candidates} / {settings.rag_top_k}",
        "prompt version": PROMPT_VERSION,
        "today for undated questions": EVAL_TODAY.isoformat(),
        "commit": git_commit(),
    }
    try:
        results = run(modes, questions, service, judge, run_id=run_id, workers=args.workers)
    except RunAborted as exc:
        raise SystemExit(f"stopped: {exc}") from exc
    report = write_report(args.out / run_id, config, results)
    print(f"report: {report}")


if __name__ == "__main__":
    main()
