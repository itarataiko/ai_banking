# ai_banking

An AI assistant for the accounting team of **BankB**, a fictional bank. It answers questions about
internal accounting policies with citations, and an agent checks ledger postings against the
posting rules and drafts corrections that the chief accountant must approve.

This is a portfolio project. All documents, accounts and postings are synthetic.

**Status:** stage 2 of 8 — synthetic data and golden sets. See [docs/BACKLOG.md](docs/BACKLOG.md).

## What it demonstrates

- RAG over internal documents: ingestion, chunking, embeddings in pgvector, hybrid search, answers
  with citations, honest "not in the documents" answers
- An agent (LangGraph) that calls a core banking API and a ledger database, with human approval
  before any write; the same tools exposed as an MCP server
- Evaluation in CI: retrieval and answer quality, agent accuracy, prompt-injection attacks,
  personal-data leaks, latency and cost
- Production setup: Docker, Terraform on AWS, GitHub Actions, observability

## Quick start

```bash
docker compose up --build                       # PostgreSQL, migrations, API
curl localhost:8000/health
docker compose --profile seed run --rm seed     # generate BankB's data and load it
```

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
```
