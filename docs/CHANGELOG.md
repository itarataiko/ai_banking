# Changelog

Newest first. One entry per change: what changed and why.

## 2026-12-18 — Stage 3: RAG and the eval harness

- `llm/`: one provider interface for OpenAI (Responses API) and Claude (Messages API), embeddings
  from OpenAI for both, fakes for tests. Every call goes through `MeteredChat` /
  `MeteredEmbedder` and lands in `model_calls` with user, purpose, tokens, cost and latency.
  Prices live in one table; a model without a price refuses to start.
- `rag/`: Markdown and PDF policies parse into the same numbered clauses (a test compares all eight
  PDFs with their sources); chunks are windows of clauses with overlap; pgvector (HNSW) plus
  PostgreSQL full-text, fused by reciprocal rank, filtered to the versions in force on the
  question's date, then reranked by the answer model. Answers cite `[S1]`-style sources; code
  drops citations to nothing and turns uncited answers into "the policies do not cover this".
- `privacy.py`: IBANs, phones and tax numbers are masked before any model call and restored in the
  answer. Names come in stage 5 with the customer list.
- `POST /ask` with `X-User-Id` until sign-in arrives in stage 5.
- `evals/`: the 60 questions in two modes (no-RAG baseline and RAG): Recall@5, MRR, hit@5,
  groundedness and correctness by a judge that must be a different model, honest and false
  refusals, key-fact recall, citation accuracy, latency, cost; a 10% judge sample for a person to
  check. `evals.chunking` picks the smallest chunk size that meets the Recall@5 threshold.
- CI runs the whole chain on fake models (no keys, no spend) and asks the containerised API a
  question; `eval.yml` runs the real models when the repository has the keys.
- Migration `0003_rag.sql`: `chunks` and `model_calls`. `load --replace` also clears the index.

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
