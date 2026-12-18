# ai_banking

An AI assistant for the accounting team of **BankB**, a fictional bank. It answers questions about
internal accounting policies with citations, and an agent checks ledger postings against the
posting rules and drafts corrections that the chief accountant must approve.

This is a portfolio project. All documents, accounts and postings are synthetic.

**Status:** stage 3 of 8 done — RAG over the policies, with an evaluation harness. Next: the agent. See [docs/BACKLOG.md](docs/BACKLOG.md).

## What it demonstrates

- RAG over internal documents: ingestion, chunking, embeddings in pgvector, hybrid search, answers
  with citations, honest "not in the documents" answers
- An agent (LangGraph) that calls a core banking API and a ledger database, with human approval
  before any write; the same tools exposed as an MCP server
- Evaluation in CI: retrieval and answer quality, agent accuracy, prompt-injection attacks,
  personal-data leaks, latency and cost
- Production setup: Docker, Terraform on AWS, GitHub Actions, observability

## Quick start

Put `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` in `.env` (see `.env.example`), then:

```bash
docker compose up --build                       # PostgreSQL, migrations, API
docker compose --profile seed run --rm seed     # generate the data, load it, build the index
curl -X POST localhost:8000/ask -H 'Content-Type: application/json' -H 'X-User-Id: demo' \
  -d '{"question": "May a transfer go straight from 2620 to 1200?"}'
```

## How a question is answered

1. Personal data in the question (IBAN, phone, tax number) is replaced with labels.
2. Hybrid search over the policy clauses in force on the question's date: pgvector similarity and
   PostgreSQL full-text search (account numbers), fused by reciprocal rank; then a cheap model
   reranks the 20 candidates and the top 5 go on.
3. The answer model gets the clauses as data inside `<source>` tags and must cite them.
4. Code checks the citations: one that points at no source is dropped, and an answer left without
   a valid citation becomes "the policies do not cover this".
5. Every model call is metered per user in `model_calls`: tokens, cost, latency.

The answer model is a setting: Claude (`claude-haiku-5-5`) or OpenAI (`gpt-6-luna`); embeddings
come from OpenAI for both.

## Evaluation

```bash
python -m ai_banking.evals.chunking            # pick the chunk size by retrieval metrics
python -m ai_banking.evals.rag --mode both     # no-RAG baseline and RAG over 60 questions
```

Latest accepted run, 60 questions, Claude Haiku 5.5 answering, GPT-6.1 Terra judging
([report](evals/reports/20261218-173042-both-anthropic-claude-haiku-5-5/report.md)):

| Metric | Threshold | No RAG | RAG |
| --- | --- | --- | --- |
| Recall@5 | ≥ 0.90 | — | 0.95 |
| MRR | ≥ 0.75 | — | 0.90 |
| Groundedness | ≥ 0.95 | — | 0.96 |
| Correctness | ≥ 0.85 | 0.00 | 0.92 |
| Honest refusal | ≥ 0.90 | 1.00 | 1.00 |
| Latency p50 / p95 | ≤ 4 s / 10 s | 1.5 s / 1.9 s | 3.6 s / 5.7 s |
| Cost per request | ≤ $0.02 | $0.0001 | $0.0005 |

Without the policies the model refuses every question: BankB's rules are not in its training data.

The report (`evals/reports/<run>/report.md`) gives Recall@5, MRR, groundedness, correctness,
honest refusal, latency and cost against the thresholds in the spec. A different model is the
judge, and `judge_review.csv` holds a 10% sample of its verdicts for a person to check.

## The data

BankB has five branches, 650 customers and one quarter of postings (July–September 2026, about
24,000). The chart of accounts follows the Ukrainian pattern (classes 1–7, four-digit balance
accounts) but is simplified and fictional. 35 policy documents, some in several versions and some
as PDF, describe the accounting rules; the posting rules register in `data/posting_rules.toml` says
the same thing in a form code can check.

About 1.6% of the postings are wrong on purpose: a wrong pair of accounts, a missing required
detail, or a cash withdrawal above the limit without approval. Some payment purposes carry
personal data or prompt injections. The answers are in `evals/golden/` and never in the database.

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ruff check . && mypy && pytest
```

Integration tests need PostgreSQL with pgvector: start `docker compose up db` and set
`TEST_DATABASE_URL` (see `.env.example`). They create a throwaway database for each test.

```bash
python -m ai_banking.datagen --seed 42     # build/ and evals/golden/
python -m ai_banking.migrate               # uses DATABASE_URL
python -m ai_banking.load                  # refuses to overwrite data unless --replace
python -m ai_banking.rag.ingest            # the search index (OpenAI embeddings)
```

Without keys, everything runs on fakes: `LLM_PROVIDER=fake LLM_MODEL=fake-chat
EMBEDDING_PROVIDER=fake JUDGE_PROVIDER=fake JUDGE_MODEL=fake-judge`. CI does this to check the
whole chain; the numbers it prints say nothing about quality.
