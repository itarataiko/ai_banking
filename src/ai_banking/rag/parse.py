"""Turn a policy file (Markdown or PDF) into numbered clauses with their section headings (FR-1).

Both formats come down to lines: a title, section headings like "2. Postings" and clauses like
"2.3 A posting ...". PDF text wraps long lines, so a line that does not start the next expected
number is a continuation of the clause before it. Expecting the next number (not any number)
keeps a wrapped line that happens to start with "4.1" from being taken for a clause.
"""

import re
from dataclasses import dataclass
from pathlib import Path

HEADING = re.compile(r"^(\d+)\.\s+(\S.*)$")
CLAUSE = re.compile(r"^(\d+)\.(\d+)\s+(\S.*)$")


@dataclass(frozen=True)
class Clause:
    section: str  # "2.3"
    heading: str  # "2. Postings"
    text: str


@dataclass(frozen=True)
class ParsedDoc:
    doc_id: str
    version: int
    title: str
    clauses: tuple[Clause, ...]


class ParseError(ValueError):
    pass


def parse_lines(lines: list[str], doc_id: str, version: int) -> ParsedDoc:
    title_parts: list[str] = []
    clauses: list[Clause] = []
    heading = ""
    section_no = 0
    clause_no = 0
    current: list[str] | None = None
    current_id = ""

    def close() -> None:
        nonlocal current
        if current is not None:
            clauses.append(Clause(current_id, heading, " ".join(current)))
            current = None

    for raw in lines:
        line = raw.strip().lstrip("#").strip()
        if not line:
            continue
        h = HEADING.match(line)
        c = CLAUSE.match(line)
        if h and int(h[1]) == section_no + 1 and not c:
            close()
            section_no, clause_no = int(h[1]), 0
            heading = f"{h[1]}. {h[2]}"
        elif c and int(c[1]) == section_no and int(c[2]) == clause_no + 1:
            close()
            clause_no = int(c[2])
            current_id = f"{c[1]}.{c[2]}"
            current = [c[3]]
        elif current is not None:
            current.append(line)
        elif section_no == 0 and (title_parts or line.startswith(f"{doc_id} ")):
            title_parts.append(line)
    close()
    if not clauses:
        raise ParseError(f"{doc_id} v{version}: no numbered clauses found")
    title = " ".join(title_parts).removeprefix(f"{doc_id} ").strip()
    return ParsedDoc(doc_id, version, title, tuple(clauses))


def read_pdf_lines(path: Path) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    return [line for page in reader.pages for line in (page.extract_text() or "").splitlines()]


def read_md_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if text.startswith("---\n"):
        text = text[4:].partition("\n---\n")[2]
    return text.splitlines()


def parse_file(path: Path, doc_id: str, version: int) -> ParsedDoc:
    if path.suffix == ".pdf":
        return parse_lines(read_pdf_lines(path), doc_id, version)
    if path.suffix == ".md":
        return parse_lines(read_md_lines(path), doc_id, version)
    raise ParseError(f"{path.name}: unsupported format")
