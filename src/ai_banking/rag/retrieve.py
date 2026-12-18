"""Hybrid search (FR-3): vector similarity and full-text, fused by reciprocal rank.

Only versions in force on the question date take part (FR-5). Vector search finds paraphrases;
full-text search finds exact terms such as account numbers, which embeddings blur.
"""

from dataclasses import dataclass, replace
from datetime import date

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector

from ai_banking.llm.base import Embedder

RRF_K = 60  # the usual constant from the reciprocal rank fusion paper

IN_FORCE = "effective_from <= %(as_of)s AND (effective_to IS NULL OR effective_to >= %(as_of)s)"

VECTOR_SQL = f"""
SELECT chunk_id FROM chunks
WHERE {IN_FORCE}
ORDER BY embedding <=> %(vec)s
LIMIT %(n)s
"""

# plainto_tsquery joins words with AND, which is too strict for a question; switch to OR and let
# the rank decide.
TEXT_SQL = f"""
WITH q AS (
    SELECT replace(plainto_tsquery('english', %(question)s)::text, '&', '|')::tsquery AS query
)
SELECT chunk_id FROM chunks, q
WHERE {IN_FORCE} AND q.query <> ''::tsquery AND tsv @@ q.query
ORDER BY ts_rank_cd(tsv, q.query) DESC, chunk_id
LIMIT %(n)s
"""

ROWS_SQL = """
SELECT chunk_id, doc_id, version, title, sections, heading, content, effective_from,
       effective_to, embedding_model
FROM chunks WHERE chunk_id = ANY(%(ids)s)
"""


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    doc_id: str
    version: int
    title: str
    sections: tuple[str, ...]
    heading: str
    content: str
    effective_from: date
    effective_to: date | None
    score: float
    vector_rank: int | None
    text_rank: int | None


class IndexMismatchError(RuntimeError):
    pass


def search(
    conn: psycopg.Connection[tuple[object, ...]],
    embedder: Embedder,
    question: str,
    as_of: date,
    *,
    candidates: int = 20,
) -> list[Hit]:
    register_vector(conn)
    vec = Vector(embedder.embed([question]).vectors[0])
    params = {"vec": vec, "question": question, "as_of": as_of, "n": candidates}
    with conn.transaction():
        # The table is small; a wide search list makes the HNSW result practically exact even
        # with the date filter applied after the index scan.
        conn.execute("SET LOCAL hnsw.ef_search = 200")
        by_vector = [str(r[0]) for r in conn.execute(VECTOR_SQL, params).fetchall()]
    by_text = [str(r[0]) for r in conn.execute(TEXT_SQL, params).fetchall()]

    scores: dict[str, float] = {}
    for ranking in (by_vector, by_text):
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)
    order = sorted(scores, key=lambda cid: (-scores[cid], cid))[:candidates]
    if not order:
        return []

    rows = {str(r[0]): r for r in conn.execute(ROWS_SQL, {"ids": order}).fetchall()}
    models = {str(r[9]) for r in rows.values()}
    if models != {embedder.model}:
        raise IndexMismatchError(
            f"the index was built with {sorted(models)}, the question with {embedder.model};"
            " rebuild it with `python -m ai_banking.rag.ingest`"
        )
    vrank = {cid: i for i, cid in enumerate(by_vector, start=1)}
    trank = {cid: i for i, cid in enumerate(by_text, start=1)}
    hits = []
    for cid in order:
        r = rows[cid]
        hits.append(
            Hit(
                chunk_id=cid,
                doc_id=str(r[1]),
                version=int(str(r[2])),
                title=str(r[3]),
                sections=tuple(r[4]),  # type: ignore[arg-type]
                heading=str(r[5]),
                content=str(r[6]),
                effective_from=r[7],  # type: ignore[arg-type]
                effective_to=r[8],  # type: ignore[arg-type]
                score=scores[cid],
                vector_rank=vrank.get(cid),
                text_rank=trank.get(cid),
            )
        )
    return hits


def renumber(hits: list[Hit]) -> list[Hit]:
    """Scores after reranking are just the new order, highest first."""
    n = len(hits)
    return [replace(h, score=float(n - i)) for i, h in enumerate(hits)]
