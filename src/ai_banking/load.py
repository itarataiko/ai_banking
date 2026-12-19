"""Load the generated data into PostgreSQL: reference data from data/, the rest from build/.

    python -m ai_banking.datagen && python -m ai_banking.load            # into DATABASE_URL
    python -m ai_banking.load --replace                                  # wipe and reload

This seeds the reporting database the assistant reads. Wiping it is a "rewrite data" action, so
the loader refuses to touch tables that already hold data unless --replace is given.
"""

import argparse
import csv
from collections.abc import Collection, Iterable, Sequence
from pathlib import Path

import psycopg
from psycopg import sql

from ai_banking.config import get_settings
from ai_banking.ledger.chart import load_chart
from ai_banking.ledger.rules import load_register
from ai_banking.paths import ROOT

# In foreign-key order: parents before children.
TABLES = (
    "branches",
    "chart_of_accounts",
    "operations",
    "allowed_correspondences",
    "approval_limits",
    "fx_rates",
    "customers",
    "employees",
    "accounts",
    "postings",
    "documents",
)
# Tables built from the loaded data; --replace clears them too.
DEPENDENT = ("chunks", "correction_drafts")
NULLABLE_IN_POSTINGS = {
    "document_number",
    "payment_purpose",
    "counterparty_name",
    "counterparty_iban",
    "approved_by",
}


class LoadError(RuntimeError):
    pass


def _csv_rows(
    path: Path, nullable: Collection[str] = ()
) -> tuple[list[str], list[list[str | None]]]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        null_idx = {i for i, col in enumerate(header) if col in nullable}
        rows = [
            [None if (i in null_idx and v == "") else v for i, v in enumerate(row)]
            for row in reader
        ]
    return header, rows


def _copy(
    cur: psycopg.Cursor[tuple[object, ...]],
    table: str,
    columns: Sequence[str],
    rows: Iterable[Sequence[object]],
) -> int:
    query = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(table), sql.SQL(", ").join(sql.Identifier(c) for c in columns)
    )
    n = 0
    with cur.copy(query) as copy:
        for row in rows:
            copy.write_row(row)
            n += 1
    return n


def _exists(cur: psycopg.Cursor[tuple[object, ...]], table: str) -> bool:
    row = cur.execute("SELECT to_regclass(%s) IS NOT NULL", (table,)).fetchone()
    return bool(row and row[0])


def load(database_url: str, data_dir: Path, *, replace: bool = False) -> dict[str, int]:
    if not (data_dir / "postings.csv").exists():
        raise LoadError(f"{data_dir} has no postings.csv; run `python -m ai_banking.datagen` first")
    chart = load_chart()
    register = load_register()
    counts: dict[str, int] = {}
    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        filled = [
            t
            for t in TABLES
            if cur.execute(
                sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(sql.Identifier(t))
            ).fetchone()
            == (True,)
        ]
        if filled and not replace:
            raise LoadError(f"tables already hold data: {', '.join(filled)}; pass --replace")
        if filled:
            # The search index (stage 3) points at documents; it is rebuilt from them anyway.
            dependent = [t for t in DEPENDENT if _exists(cur, t)]
            cur.execute(
                sql.SQL("TRUNCATE {}").format(
                    sql.SQL(", ").join(map(sql.Identifier, (*TABLES, *dependent)))
                )
            )

        header, rows = _csv_rows(data_dir / "branches.csv")
        counts["branches"] = _copy(cur, "branches", header, rows)
        ordered = sorted(chart.values(), key=lambda e: (len(e.code), e.code))
        counts["chart_of_accounts"] = _copy(
            cur,
            "chart_of_accounts",
            ("code", "level", "name", "type", "parent"),
            iter([(e.code, e.level, e.name, e.type, e.parent) for e in ordered]),
        )
        ops = list(register.operations.values())
        counts["operations"] = _copy(
            cur,
            "operations",
            ("code", "family", "policy", "required_fields"),
            iter([(o.code, o.family, o.policy, list(o.required)) for o in ops]),
        )
        counts["allowed_correspondences"] = _copy(
            cur,
            "allowed_correspondences",
            ("operation", "debit_account", "credit_account"),
            iter([(o.code, d, c) for o in ops for d in o.debit for c in o.credit]),
        )
        counts["approval_limits"] = _copy(
            cur,
            "approval_limits",
            ("operation", "threshold_uah", "effective_from", "effective_to", "policy"),
            iter(
                [
                    (
                        lim.operation,
                        lim.threshold_uah,
                        lim.effective_from,
                        lim.effective_to,
                        lim.policy,
                    )
                    for lim in register.limits
                ]
            ),
        )
        counts["fx_rates"] = _copy(
            cur, "fx_rates", ("currency", "uah_per_unit"), iter(register.fx_rates.items())
        )
        for table, nullable in (
            ("customers", set()),
            ("employees", set()),
            ("accounts", {"owner_id", "iban"}),
            ("postings", NULLABLE_IN_POSTINGS),
        ):
            header, rows = _csv_rows(data_dir / f"{table}.csv", nullable)
            counts[table] = _copy(cur, table, header, rows)
        header, rows = _csv_rows(
            data_dir / "policies" / "index.csv", {"effective_to", "supersedes", "superseded_by"}
        )
        counts["documents"] = _copy(cur, "documents", header, rows)
    return counts


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Load generated data into PostgreSQL.")
    parser.add_argument("--data", type=Path, default=ROOT / "build")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--replace", action="store_true", help="wipe the tables and reload")
    args = parser.parse_args(argv)
    counts = load(args.database_url or get_settings().database_url, args.data, replace=args.replace)
    for table, n in counts.items():
        print(f"{table:24} {n:>7}")
    if args.replace:
        print("the search index was cleared; rebuild it: python -m ai_banking.rag.ingest")


if __name__ == "__main__":
    main()
