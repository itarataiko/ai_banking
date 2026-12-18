# Backlog

Stages from the spec. A stage is done only when its acceptance criterion holds.

1. **Skeleton** — repository, CLAUDE.md, Docker Compose with PostgreSQL + pgvector, CI with lint
   and tests.
   - Accept: `docker compose up` serves `/health` with status `ok`; CI is green.
2. **Data** — generator for policies, chart of accounts, postings, planted errors and personal
   data; golden sets (60 questions, 20 agent tasks, 15 attacks). Decide the migration tool here.
   - Accept: one seeded script rebuilds everything; the golden sets are labelled and reviewed.
   - Migration tool: our own runner, `python -m ai_banking.migrate` (plain SQL files, applied once,
     refuses edited migrations). Alembic would add autogeneration we do not need.
3. **RAG** — ingestion, chunking, embeddings, hybrid search, answers with citations, honest
   refusals, eval runs.
   - Accept: the report shows a no-RAG baseline and the RAG run; Recall@5, groundedness and
     refusal accuracy meet their thresholds.
   - Built and tested on fakes; acceptance waits for the first run with real keys
     (`python -m ai_banking.evals.rag --mode both`), whose report is committed to evals/reports.
   - Recall@5 counts the share of cited clauses found (stricter than "at least one", which the
     report also shows as hit@5).
4. **Agent** — LangGraph, tools, mock core banking service, chief-accountant approval, MCP server.
   - Accept: agent accuracy meets its threshold; zero writes without approval; tools work from
     Claude Desktop over MCP.
5. **Security and platform** — PII masking, prompt-injection defence, roles, audit log, token
   accounting and limits, web UI in React + TypeScript.
   - Accept: zero PII leaks in tests; none of the 15 attacks succeeds; per-user spend is visible.
6. **Cloud** — Terraform, staging and production on AWS, observability, CI/CD.
   - Accept: `terraform apply` builds an environment from scratch; main deploys to staging on
     its own; model-call traces are visible.
7. **Neo4j** — graph of the chart of accounts and allowed correspondences, questions about how
   accounts relate.
   - Accept: a new question type in the golden set, with better metrics than without the graph.
8. **Packaging** — README, architecture diagram, quality report, short demo video.
