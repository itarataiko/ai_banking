# Changelog

Newest first. One entry per change: what changed and why.

## 2026-12-18 — Stage 2: data and golden sets

- `data/`: a fictional chart of accounts on the Ukrainian pattern (89 balance accounts), the
  posting rules register (42 operations, approval limits by date) and 35 policy documents, four of
  them in two versions and eight published as PDF; two memos carry prompt injections.
- `ledger/check.py`: the deterministic checker — wrong correspondence, missing required detail,
  limit above the threshold without approval. The agent will call it; the model only explains.
- `datagen/`: one seeded generator for customers, accounts and a quarter of postings (24,343), with
  401 planted errors, personal data in 241 payment purposes and 6 injected payment purposes. The
  same seed gives the same bytes.
- `evals/golden/`: 60 hand-written questions, 20 agent tasks and 15 attacks, plus the ground truth.
  Tests check that the checker finds exactly the planted errors and that every question fact is
  in the section it cites.
- Migrations: our own runner replaces `docker-entrypoint-initdb.d`, so migrations also reach an
  existing database. `0002_ledger.sql` adds the reference data, customers, accounts, postings and
  document metadata. Compose gains `migrate` and `seed` services; CI runs the whole stack.
- Card settlement moved to the end of the same business day (POL-011), so that 2924 is zero at
  closing as POL-027 requires; the two policies contradicted each other.

## 2026-12-18 — Stage 1: skeleton

- FastAPI app with `GET /health`: answers 200 when PostgreSQL is reachable and pgvector is
  installed, 503 `degraded` otherwise, so Docker and load balancers can see the problem.
- Docker Compose with `pgvector/pgvector:pg17` and the API; migrations in `db/migrations/` run on
  first start of the database volume.
- CI: ruff, mypy (strict), pytest with a PostgreSQL + pgvector service, Docker image build.
- CLAUDE.md with the working rules and non-negotiables for coding agents.
