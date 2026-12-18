"""Pick the chunk size by retrieval metrics (FR-2): rebuild the index for each setting, measure.

    python -m ai_banking.evals.chunking            # tries 1/0, 2/1, 3/1; keeps the best

Bigger chunks cover more clauses, so Recall@5 grows with size almost by itself; but they send the
model more text and make citations coarser. The rule: the smallest setting whose Recall@5 meets
the threshold (0.90), else the one with the best Recall@5. Embedding the 35 policies costs a
fraction of a cent per setting; the index is left built with the chosen setting.
"""

import argparse
from pathlib import Path

import psycopg

from ai_banking.config import get_settings
from ai_banking.evals.metrics import THRESHOLDS
from ai_banking.evals.rag import build_service, load_questions, run
from ai_banking.llm.metered import MeteredEmbedder, db_recorder
from ai_banking.paths import ROOT
from ai_banking.rag.ingest import ingest

SETTINGS = ((1, 0), (2, 1), (3, 1))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Compare chunk sizes by retrieval metrics.")
    parser.add_argument("--data", type=Path, default=ROOT / "build")
    parser.add_argument("--reranker", choices=("llm", "none"), default="none")
    args = parser.parse_args(argv)
    settings = get_settings()
    record = db_recorder(settings.database_url)
    service = build_service(settings, record, args.reranker)
    embedder = MeteredEmbedder(service.embedder, record, "system", "ingest")
    questions = [q for q in load_questions() if q.answerable]

    scores: dict[tuple[int, int], dict[str, float]] = {}
    for size, overlap in SETTINGS:
        with psycopg.connect(settings.database_url) as conn:
            ingest(conn, embedder, args.data / "policies", size=size, overlap=overlap)
        _, summary = run(
            ["retrieval"],
            questions,
            service,
            None,
            run_id=f"chunking-{size}-{overlap}",
            progress=lambda _: None,
        )["retrieval"]
        scores[(size, overlap)] = summary
        print(
            f"size {size}, overlap {overlap}: Recall@5 {summary['recall_at_5']:.3f},"
            f" MRR {summary['mrr']:.3f}, hit@5 {summary['hit_at_5']:.3f}"
        )
    good = [k for k in SETTINGS if scores[k]["recall_at_5"] >= THRESHOLDS["recall_at_5"][1]]
    best = (
        good[0] if good else max(scores, key=lambda k: (scores[k]["recall_at_5"], scores[k]["mrr"]))
    )
    with psycopg.connect(settings.database_url) as conn:
        ingest(conn, embedder, args.data / "policies", size=best[0], overlap=best[1])
    print(f"chosen: size {best[0]}, overlap {best[1]}; the index is built with it")


if __name__ == "__main__":
    main()
