"""Build the search index: parse every document, chunk it, embed the chunks, store them.

    python -m ai_banking.rag.ingest [--data build] [--size 1 --overlap 0]

The documents table (filled by `python -m ai_banking.load`) says which files exist and when each
version is in force. The index is rebuilt as a whole, in one transaction.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector

from ai_banking.config import get_settings
from ai_banking.llm.base import Embedder
from ai_banking.llm.factory import make_embedder
from ai_banking.llm.metered import MeteredEmbedder, db_recorder
from ai_banking.paths import ROOT
from ai_banking.rag.chunk import Chunk, make_chunks
from ai_banking.rag.parse import parse_file


@dataclass(frozen=True)
class IngestResult:
    documents: int
    chunks: int
    embedding_model: str
    chunking: str


class IngestError(RuntimeError):
    pass


def ingest(
    conn: psycopg.Connection[tuple[object, ...]],
    embedder: Embedder,
    policies_dir: Path,
    *,
    size: int = 1,
    overlap: int = 0,
) -> IngestResult:
    docs = conn.execute(
        "SELECT doc_id, version, file_name, effective_from, effective_to, status"
        " FROM documents ORDER BY doc_id, version"
    ).fetchall()
    if not docs:
        raise IngestError("the documents table is empty; run `python -m ai_banking.load` first")
    rows: list[tuple[Chunk, object, object, object]] = []
    for doc_id, version, file_name, eff_from, eff_to, status in docs:
        path = policies_dir / str(file_name)
        if not path.exists():
            raise IngestError(f"{path} is missing; run `python -m ai_banking.datagen` first")
        parsed = parse_file(path, str(doc_id), int(str(version)))
        for chunk in make_chunks(parsed, size, overlap):
            rows.append((chunk, eff_from, eff_to, status))

    embedding = embedder.embed([chunk.embedding_text() for chunk, *_ in rows])
    if any(len(v) != embedder.dimensions for v in embedding.vectors):
        raise IngestError("the embedder returned vectors of the wrong size")
    chunking = f"{size}/{overlap}"
    register_vector(conn)
    with conn.transaction():
        conn.execute("DELETE FROM chunks")
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (chunk_id, doc_id, version, title, sections, heading, content,"
                " effective_from, effective_to, status, embedding, embedding_model, chunking)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        c.chunk_id,
                        c.doc_id,
                        c.version,
                        c.title,
                        list(c.sections),
                        c.heading,
                        c.content,
                        eff_from,
                        eff_to,
                        status,
                        vector_literal(vec),
                        embedder.model,
                        chunking,
                    )
                    for (c, eff_from, eff_to, status), vec in zip(
                        rows, embedding.vectors, strict=True
                    )
                ],
            )
    return IngestResult(len(docs), len(rows), embedder.model, chunking)


def vector_literal(values: list[float]) -> Vector:
    return Vector(values)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build the search index over the policies.")
    parser.add_argument("--data", type=Path, default=ROOT / "build")
    parser.add_argument("--size", type=int, default=1, help="clauses per chunk")
    parser.add_argument("--overlap", type=int, default=0, help="clauses shared by neighbours")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)
    settings = get_settings()
    url = args.database_url or settings.database_url
    embedder = MeteredEmbedder(make_embedder(settings), db_recorder(url), "system", "ingest")
    with psycopg.connect(url) as conn:
        result = ingest(
            conn, embedder, args.data / "policies", size=args.size, overlap=args.overlap
        )
    print(
        f"indexed {result.chunks} chunks from {result.documents} documents"
        f" with {result.embedding_model}, chunking {result.chunking}"
    )


if __name__ == "__main__":
    main()
