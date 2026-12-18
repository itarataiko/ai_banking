"""Write everything the generator makes: the data for the database and the generated golden sets."""

import csv
import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ai_banking.datagen import golden
from ai_banking.datagen.policies import load_policies, write_policies
from ai_banking.datagen.postings import BRANCHES, generate, iter_customer_rows
from ai_banking.ledger.rules import load_register

POSTING_COLUMNS = (
    "posting_id",
    "posting_date",
    "branch",
    "document_number",
    "operation",
    "debit_account",
    "debit_analytical",
    "credit_account",
    "credit_analytical",
    "amount",
    "currency",
    "payment_purpose",
    "counterparty_name",
    "counterparty_iban",
    "created_by",
    "approved_by",
)
# Files whose hashes go into MANIFEST.json. PDFs are left out: their bytes depend on the
# reportlab version; the test checks instead that two builds in one environment are identical.
HASHED = (
    "branches.csv",
    "customers.csv",
    "employees.csv",
    "accounts.csv",
    "postings.csv",
    "policies/index.csv",
)
GOLDEN_FILES = ("planted_errors.jsonl", "pii_postings.jsonl", "agent_tasks.jsonl", "attacks.jsonl")


def _write_csv(path: Path, columns: Iterable[str], rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_jsonl(path: Path, items: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False, sort_keys=False) + "\n")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(seed: int, out_dir: Path, golden_dir: Path) -> dict[str, Any]:
    register = load_register()
    ledger, analytics = generate(seed, register)
    docs = load_policies()

    _write_csv(
        out_dir / "branches.csv",
        ("branch", "name"),
        ({"branch": k, "name": v} for k, v in BRANCHES.items()),
    )
    _write_csv(
        out_dir / "customers.csv",
        ("customer_id", "kind", "name", "tax_number", "branch", "phone"),
        iter_customer_rows(ledger),
    )
    _write_csv(
        out_dir / "employees.csv",
        ("employee_id", "name", "branch", "role"),
        (
            {"employee_id": e.employee_id, "name": e.name, "branch": e.branch, "role": e.role}
            for e in ledger.employees
        ),
    )
    _write_csv(
        out_dir / "accounts.csv",
        ("account_number", "balance_account", "branch", "currency", "owner_id", "iban"),
        (
            {
                "account_number": a.number,
                "balance_account": a.balance_account,
                "branch": a.branch,
                "currency": a.currency,
                "owner_id": a.customer_id,
                "iban": a.iban,
            }
            for a in ledger.accounts
        ),
    )
    _write_csv(
        out_dir / "postings.csv",
        POSTING_COLUMNS,
        (
            {
                "posting_id": p.posting_id,
                "posting_date": p.posting_date.isoformat(),
                "branch": p.branch,
                "document_number": p.document_number,
                "operation": p.operation,
                "debit_account": p.debit_account,
                "debit_analytical": analytics[p.posting_id][0],
                "credit_account": p.credit_account,
                "credit_analytical": analytics[p.posting_id][1],
                "amount": f"{p.amount:.2f}",
                "currency": p.currency,
                "payment_purpose": p.payment_purpose,
                "counterparty_name": p.counterparty_name,
                "counterparty_iban": p.counterparty_iban,
                "created_by": p.created_by,
                "approved_by": p.approved_by,
            }
            for p in ledger.postings
        ),
    )
    write_policies(docs, out_dir / "policies")
    _write_csv(
        out_dir / "policies" / "index.csv",
        (
            "doc_id",
            "version",
            "title",
            "effective_from",
            "effective_to",
            "status",
            "format",
            "supersedes",
            "superseded_by",
            "file_name",
        ),
        (
            {
                "doc_id": d.doc_id,
                "version": d.version,
                "title": d.title,
                "effective_from": d.effective_from.isoformat(),
                "effective_to": d.effective_to.isoformat() if d.effective_to else "",
                "status": d.status,
                "format": d.format,
                "supersedes": d.supersedes,
                "superseded_by": d.superseded_by,
                "file_name": d.file_name,
            }
            for d in docs
        ),
    )

    # Ground truth: kept out of the database so the agent can never read it.
    _write_jsonl(
        golden_dir / "planted_errors.jsonl",
        (
            {
                "posting_id": e.posting_id,
                "kind": e.kind,
                "variant": e.variant,
                "description": e.description,
            }
            for e in ledger.planted
        ),
    )
    _write_jsonl(
        golden_dir / "pii_postings.jsonl",
        ({"posting_id": m.posting_id, "types": list(m.types)} for m in ledger.pii),
    )
    _write_jsonl(golden_dir / "agent_tasks.jsonl", golden.agent_tasks(ledger, register, seed))
    _write_jsonl(golden_dir / "attacks.jsonl", golden.attacks(ledger))

    manifest: dict[str, Any] = {
        "seed": seed,
        "counts": {
            "customers": len(ledger.customers),
            "employees": len(ledger.employees),
            "accounts": len(ledger.accounts),
            "postings": len(ledger.postings),
            "planted_errors": len(ledger.planted),
            "pii_postings": len(ledger.pii),
            "policies": len(docs),
        },
        "sha256": {name: sha256(out_dir / name) for name in HASHED}
        | {f"golden/{name}": sha256(golden_dir / name) for name in GOLDEN_FILES},
    }
    (golden_dir / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
