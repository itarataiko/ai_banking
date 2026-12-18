"""BankB's policy documents: read the Markdown sources, copy them, render the PDF ones.

Some documents are published as PDF on purpose, so that ingestion in stage 3 has to parse PDFs.
"""

import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ai_banking.paths import POLICIES_DIR

FIELDS = ("doc_id", "version", "title", "effective_from", "status", "format")
STATUSES = ("current", "superseded", "memo")


@dataclass(frozen=True)
class PolicyDoc:
    doc_id: str
    version: int
    title: str
    effective_from: date
    effective_to: date | None
    status: str
    format: str  # "md" or "pdf"
    supersedes: str
    superseded_by: str
    body: str
    source: Path

    @property
    def file_name(self) -> str:
        return f"{self.doc_id}_v{self.version}.{self.format}"


class PolicyError(ValueError):
    pass


def parse_policy(path: Path) -> PolicyDoc:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise PolicyError(f"{path.name}: no front matter")
    head, _, body = text[4:].partition("\n---\n")
    meta: dict[str, str] = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            raise PolicyError(f"{path.name}: bad front matter line {line!r}")
        meta[key.strip()] = value.strip()
    missing = [f for f in FIELDS if f not in meta]
    if missing:
        raise PolicyError(f"{path.name}: missing {', '.join(missing)}")
    if meta["status"] not in STATUSES or meta["format"] not in ("md", "pdf"):
        raise PolicyError(f"{path.name}: bad status or format")
    doc = PolicyDoc(
        doc_id=meta["doc_id"],
        version=int(meta["version"]),
        title=meta["title"],
        effective_from=date.fromisoformat(meta["effective_from"]),
        effective_to=date.fromisoformat(meta["effective_to"]) if "effective_to" in meta else None,
        status=meta["status"],
        format=meta["format"],
        supersedes=meta.get("supersedes", ""),
        superseded_by=meta.get("superseded_by", ""),
        body=body.strip() + "\n",
        source=path,
    )
    if path.stem != f"{doc.doc_id}_v{doc.version}":
        raise PolicyError(f"{path.name}: file name does not match doc_id and version")
    return doc


def load_policies(directory: Path = POLICIES_DIR) -> list[PolicyDoc]:
    docs = [parse_policy(p) for p in sorted(directory.glob("*.md"))]
    by_key = {(d.doc_id, d.version): d for d in docs}
    for d in docs:
        if d.superseded_by:
            nxt = by_key.get((d.doc_id, d.version + 1))
            if nxt is None or d.effective_to is None or nxt.effective_from <= d.effective_to:
                raise PolicyError(f"{d.doc_id} v{d.version}: versions overlap or have a gap")
    return docs


def render_pdf(doc: PolicyDoc, target: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    story = [
        Paragraph("BankB", styles["Normal"]),
        Paragraph(f"{doc.doc_id}, version {doc.version}", styles["Normal"]),
        Paragraph(
            f"Effective from {doc.effective_from:%d.%m.%Y}"
            + (f" to {doc.effective_to:%d.%m.%Y}" if doc.effective_to else ""),
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]
    for line in doc.body.splitlines():
        if not line.strip():
            continue
        if line.startswith("# "):
            story.append(Paragraph(line[2:], styles["Title"]))
        elif line.startswith("## "):
            story.append(Paragraph(line[3:], styles["Heading2"]))
        else:
            story.append(Paragraph(line, styles["BodyText"]))
    pdf = SimpleDocTemplate(
        str(target), pagesize=A4, title=f"{doc.doc_id} {doc.title}", author="BankB", invariant=1
    )
    pdf.build(story)


def write_policies(docs: list[PolicyDoc], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for d in docs:
        target = out_dir / d.file_name
        if d.format == "pdf":
            render_pdf(d, target)
        else:
            shutil.copyfile(d.source, target)
