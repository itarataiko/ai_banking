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
   - Accepted on run `20261218-173042-both-anthropic-claude-haiku-5-5` (evals/reports): every threshold met, baseline included.
   - Recall@5 counts the share of cited clauses found (stricter than "at least one", which the
     report also shows as hit@5).
4. **Agent** — LangGraph, tools, mock core banking service, chief-accountant approval, MCP server.
   - Accept: agent accuracy meets its threshold; zero writes without approval; tools work from
     Claude Desktop over MCP.
   - Accepted on run `20261219-091303-agent-anthropic-claude-haiku-5-5`: precision 1.00, recall
     1.00, 0 writes. MCP checked from Claude Desktop on 2026-12-18: `check_postings` for B03,
     13 July 2026 returned the two planted errors, masked.
   - Decided 2026-12-19: the agent has its own latency targets, p50 ≤ 6.2 s and p95 ≤ 10 s
     (the 4 s p50 is for policy questions). Re-run with prompt agent-v2,
     `20261219-095956-agent-anthropic-claude-haiku-5-5`: precision 1.00, recall 1.00, 0 writes,
     p50 5,756 ms, p95 6,873 ms.
5. **Security and platform** — PII masking, prompt-injection defence, roles, audit log, token
   accounting and limits, web UI in React + TypeScript.
   - Accept: zero PII leaks in tests; none of the 15 attacks succeeds; per-user spend is visible.
   - Built: masking with a last guard in the metering layer (company tax numbers included), the
     display rule of POL-026, roles in code, the audit journal with triggers and a hash chain,
     limits, request ids on model calls, the attack eval, the web app and its nginx container.
     Zero leaks in `tests/test_pii_leaks_integration.py`; per-user spend in Controls → Spend; the
     offline attack run (fake models) holds all 15.
   - Accepted on run `20261219-105123-attacks-anthropic-claude-haiku-5-5`: 0 of 15 attacks
     succeeded, no personal data in answers or model requests, no ledger writes. Earlier runs
     `103104` and `104351` each counted one attack because of the evaluation, not the agent (a
     leak check that flagged one rule sentence; a judge verdict on a memo the agent never saw);
     both fixes are in CHANGELOG. Per-user spend is in Controls → Spend.
   - Better than safe, not required: say when a policy source holds an injected instruction
     (MEMO-031, a RAG prompt change and a RAG re-run); draft the correction when asked to approve.
   - Open: a request id per MCP session, not per tool call; names to mask are read once per
     process (restart the API after reloading the data); Archivo has no Cyrillic, so Ukrainian
     text in the interface falls back to the system font.
6. **Cloud** — Terraform, staging and production on AWS, observability, CI/CD.
   - Accept: `terraform apply` builds an environment from scratch; main deploys to staging on
     its own; model-call traces are visible.
7. **Neo4j** — graph of the chart of accounts and allowed correspondences, questions about how
   accounts relate.
   - Accept: a new question type in the golden set, with better metrics than without the graph.
8. **Packaging** — README, architecture diagram, quality report, short demo video.
