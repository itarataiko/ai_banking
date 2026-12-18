"""Chunks follow the document's structure (FR-2): a window of whole clauses, with overlap.

`size` clauses per chunk, consecutive chunks share `overlap` clauses. The defaults (one clause,
no overlap) suit short numbered clauses; the eval compares other settings.
"""

from dataclasses import dataclass

from ai_banking.rag.parse import ParsedDoc


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    version: int
    title: str
    sections: tuple[str, ...]
    heading: str
    content: str

    def embedding_text(self) -> str:
        return f"{self.doc_id} {self.title}\n{self.heading}\n{self.content}"


def make_chunks(doc: ParsedDoc, size: int = 1, overlap: int = 0) -> list[Chunk]:
    if size < 1 or not 0 <= overlap < size:
        raise ValueError("need size >= 1 and 0 <= overlap < size")
    step = size - overlap
    clauses = doc.clauses
    chunks: list[Chunk] = []
    start = 0
    while True:
        window = clauses[start : start + size]
        sections = tuple(c.section for c in window)
        headings = list(dict.fromkeys(c.heading for c in window))
        span = sections[0] if len(sections) == 1 else f"{sections[0]}-{sections[-1]}"
        chunks.append(
            Chunk(
                chunk_id=f"{doc.doc_id}_v{doc.version}#{span}",
                doc_id=doc.doc_id,
                version=doc.version,
                title=doc.title,
                sections=sections,
                heading=" / ".join(headings),
                content="\n".join(f"{c.section} {c.text}" for c in window),
            )
        )
        if start + size >= len(clauses):
            break
        start += step
    return chunks
