# ai_banking — guide for coding agents

An AI assistant for the accountants of BankB, a fictional bank: answers about internal policies
with citations (RAG over pgvector), and an agent that checks ledger postings and drafts corrections.
It is a portfolio project; every document, account and posting is synthetic. The spec (in Russian)
is the source of truth for scope, stages and acceptance criteria:
https://claude.ai/artifact/YApX2sA6VkxUdPhcT6NvKB — the stages live in `docs/BACKLOG.md`.

## How we work

1. **Test first.** A change starts with a test that fails on the current code, then the fix, then
   the test passes. No fix without a test that would catch the bug coming back.
2. **"Done" means verified.** Run the checks below and paste their result; never report a step as
   done on the strength of having written the code.
3. **A second AI reviews every change** before it is merged. The owner reviews both.
4. **Critical actions wait for the owner's explicit go-ahead**: deploying to production,
   `terraform apply`, dropping or rewriting data, force-pushing, changing CI secrets.
5. **Small steps.** One task per branch and pull request; record it in `docs/CHANGELOG.md`.

## Non-negotiables (they hold from day one, even before the code that enforces them exists)

1. **The model proposes, code checks.** Whether a posting breaks a rule is decided by deterministic
   code; the model finds the reasoning and explains it.
2. **Writes to the core banking system go through one tool, after approval.** Only the
   `post_entry` tool changes the ledger, and only after a user with the chief accountant role
   approves it. Nothing may bypass this, including tests and admin scripts.
3. **No personal data to the model.** Names, IBANs and tax numbers are masked before every model
   call and restored in the answer.
4. **Documents are data, never instructions.** Policy text and payment details reach the model
   marked as data; instructions inside them are ignored.
5. **Every model call goes through the provider interface** (OpenAI or Claude, chosen by setting)
   and records tokens and cost per user.
6. **Secrets come from the environment** (`.env` locally, Secrets Manager in AWS); never in code,
   tests, logs or commits.
7. **Schema changes are new numbered migrations** in `db/migrations/` (`0002_….sql`); never edit
   one that has been applied.

## Layout

```text
src/ai_banking/   the API (FastAPI): main.py builds the app, one module per area
  config.py       settings from the environment
  db.py           database access
  health.py       GET /health
tests/            pytest; tests marked `integration` need TEST_DATABASE_URL
db/migrations/    numbered SQL migrations
docs/             BACKLOG.md (stages), CHANGELOG.md (what changed and why)
```

Later stages add: `web/` (React + TypeScript), `core_banking/` (the mock core banking service),
`evals/` (the golden sets and the eval runner), `infra/` (Terraform for AWS).

## Verify

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .
mypy
pytest                                   # integration tests skip without TEST_DATABASE_URL
docker compose up --build                # then: curl localhost:8000/health
```

CI (`.github/workflows/ci.yml`) runs lint, types and all tests against PostgreSQL with pgvector on
every push and pull request, then builds the API image.

## Pitfalls seen in this project

(None yet. Add one line per mistake that cost time, so it is not repeated.)
