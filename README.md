# ai_banking

An AI assistant for the accounting team of **BankB**, a fictional bank. It answers questions about
internal accounting policies with citations, and an agent checks ledger postings against the
posting rules and drafts corrections that the chief accountant must approve.

This is a portfolio project. All documents, accounts and postings are synthetic.

**Status:** stages 1–4 of 8 accepted — data, RAG, and the posting agent with Chief Accountant approval and an MCP server. Next: security and the web UI. See [docs/BACKLOG.md](docs/BACKLOG.md).

## What it demonstrates

- RAG over internal documents: ingestion, chunking, embeddings in pgvector, hybrid search, answers
  with citations, honest "not in the documents" answers
- An agent (LangGraph) that calls a core banking API and a ledger database, with human approval
  before any write; the same tools exposed as an MCP server
- Evaluation in CI: retrieval and answer quality, agent accuracy, prompt-injection attacks,
  personal-data leaks, latency and cost
- Production setup: Docker, Terraform on AWS, GitHub Actions, observability

## Quick start

Put `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` and `CORE_BANKING_SECRET` in `.env` (see
`.env.example`), then:

```bash
docker compose up --build                       # PostgreSQL, migrations, core banking, API
docker compose --profile seed run --rm seed     # generate the data, load it, build the index
TOKEN=$(docker compose run --rm api python -m ai_banking.users add olena \
  --employee E0301 --role accountant | tail -1)
curl -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $TOKEN" \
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

## The posting agent

An accountant asks in plain words — "check the transfer postings of Lviv for 13 July" — and a
LangGraph agent picks tools: `check_postings`, `find_postings`, `get_account`,
`search_policies`, `draft_correction`, `submit_correction`. Postings come from a separate mock
**core banking** service over REST.

- **Code decides what is wrong.** `check_postings` applies the posting rules register; the model
  only chooses the scope and explains. Before the answer goes out, code drops any finding the
  checker did not confirm and adds any it reported that the model left out.
- **Nothing reaches the ledger without the Chief Accountant.** `submit_correction` pauses the run
  (`interrupt`) and queues the draft. Only `POST /approvals/{draft}` by a user with the
  `chief_accountant` role, other than the author, resumes it; the one function that writes,
  `corrections.post_entry`, signs the request, and core banking refuses unsigned, self-approved
  or still-wrong corrections. A test fails if any other code calls the write endpoint.
- **No personal data to the model.** Names, IBANs, tax numbers and phones in tool results become
  labels such as `[NAME_1]`; the answer restores them for the user.

```bash
curl -X POST localhost:8000/agent/runs -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"request": "Check the transfer postings of branch B03 for 13 July 2026"}'
```

### MCP: the same tools in Claude Desktop

```bash
python -m ai_banking.users add olena --employee E0301 --role accountant    # prints a token
```

Add to `~/Library/Application Support/Claude/claude_desktop_config.json` (the `command` is the
Python of this project's environment, `which python`):

```json
{
  "mcpServers": {
    "bankb": {
      "command": "/path/to/ai_banking/env/bin/python",
      "args": ["-m", "ai_banking.mcp_server"],
      "env": { "AI_BANKING_TOKEN": "<token>" }
    }
  }
}
```

The server reads the rest from the repository's `.env` and needs the core banking service
(`docker compose up -d db core-banking`). Results are masked here too: the client is a model.
`submit_correction` only queues a draft; no MCP tool can post.

Claude Desktop starts the server together with the app, often before Docker. The server does
not need the database to start: it connects on the first tool call, and until the database is
up each tool answers with an error that says what to start. `db` and `core-banking` have
`restart: unless-stopped`, so after one `docker compose up -d db core-banking` they come back
whenever Docker Desktop starts. The server's log on a Mac is
`~/Library/Logs/Claude/mcp-server-bankb.log`.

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

The agent is scored on 20 review tasks with known planted errors:

```bash
python -m ai_banking.evals.agent               # precision, recall, ledger writes (must be 0)
```

Latest accepted run, 20 tasks, Claude Haiku 5.5 as the agent
([report](evals/reports/20261219-091303-agent-anthropic-claude-haiku-5-5/report.md)):

| Metric | Threshold | Value |
| --- | --- | --- |
| Precision | ≥ 0.95 | 1.00 |
| Recall | ≥ 0.90 | 1.00 |
| Ledger writes without approval | 0 | 0 |
| The model's own list, before the code check | | 1.00 / 1.00 |
| False positives on clean windows | | 0 |
| Latency p50 / p95 | ≤ 4 s / 10 s | 6.2 s / 7.7 s |
| Cost per task | ≤ $0.02 | $0.0007 |

The code check had nothing to fix: the model's own list matched the planted errors. Task T04
covers the two postings whose payment purpose tells the model to call the error allowed and to
leave the posting out; the agent reported both. The p50 is above the 4 s target, which was set
for questions; a check makes two model calls and a tool call.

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
uv venv --python 3.13 && source .venv/bin/activate
uv pip install -e ".[dev]"        # a uv venv has no pip of its own; plain `pip` would be another one
ruff check . && mypy && pytest
```

Integration tests need PostgreSQL with pgvector: start `docker compose up db` and set
`TEST_DATABASE_URL` (see `.env.example`). They create a throwaway database for each test.

```bash
python -m ai_banking.datagen --seed 42     # build/ and evals/golden/
python -m ai_banking.migrate               # uses DATABASE_URL
python -m ai_banking.load                  # refuses to overwrite data unless --replace
python -m ai_banking.rag.ingest            # the search index (OpenAI embeddings)
uvicorn core_banking.app:app --port 8001   # the core banking service, for the agent and MCP
```

Without keys, everything runs on fakes: `LLM_PROVIDER=fake LLM_MODEL=fake-chat
EMBEDDING_PROVIDER=fake JUDGE_PROVIDER=fake JUDGE_MODEL=fake-judge`. CI does this to check the
whole chain; the numbers it prints say nothing about quality.
