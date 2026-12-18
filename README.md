# ai_banking

An AI assistant for the accounting team of **BankB**, a fictional bank. It answers questions about
internal accounting policies with citations, and an agent checks ledger postings against the
posting rules and drafts corrections that the chief accountant must approve.

This is a portfolio project. All documents, accounts and postings are synthetic.

**Status:** stage 1 of 8 — project skeleton. See [docs/BACKLOG.md](docs/BACKLOG.md).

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
docker compose up --build
curl localhost:8000/health
```

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ruff check . && mypy && pytest
```

Integration tests need PostgreSQL with pgvector: start `docker compose up db` and set
`TEST_DATABASE_URL` (see `.env.example`).
