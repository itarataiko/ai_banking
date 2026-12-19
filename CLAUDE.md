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
3. **No personal data to the model.** Names, IBANs, tax numbers and phones are masked before every
   model call. The user sees names in full and the rest as their last four characters (POL-026).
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
  migrate.py      the migration runner (python -m ai_banking.migrate)
  load.py         loads generated data into PostgreSQL (python -m ai_banking.load)
  ledger/         chart of accounts, posting rules register, the deterministic posting checker
  datagen/        the seeded generator: customers, postings, planted errors, PDFs, golden sets
  llm/            the provider interface: OpenAI, Claude, fakes; prices; metering to model_calls
  privacy.py      masking before any model call; `display` for what the user may see
  audit.py        the append-only journal with its hash chain (python -m ai_banking.audit verify)
  limits.py       requests per minute and tokens per day, per user, counted in the database
  admin.py        GET /me and the admin's views: spend, journal, quality reports
  rag/            parse, chunk, ingest, hybrid search, rerank, answer with checked citations; /ask
  agent/          LangGraph agent: tools (shared with MCP), graph with an approval interrupt, API
  corrections.py  correction drafts, approval and post_entry, the one write to the ledger
  users.py        users, roles and tokens (python -m ai_banking.users); auth.py checks tokens,
                  roles (Staff, Chief, Admin) and limits (Limited)
  core_client.py  client for the core banking API (reads, and the signed correction write)
  mcp_server.py   the agent's tools over MCP (python -m ai_banking.mcp_server)
  evals/          eval runners (rag, chunking, agent, attacks) and the judges
src/core_banking/ the mock core banking service: ledger REST API, signed corrections only
web/              the web app (React + TypeScript, Vite); nginx serves it and proxies /api/
data/             sources: chart_of_accounts.csv, posting_rules.toml, policies/*.md
evals/golden/     labelled questions, agent tasks, attacks and ground truth (never in the DB)
evals/reports/    eval reports; commit the ones a stage is accepted on
tests/            pytest; tests marked `integration` need TEST_DATABASE_URL
db/migrations/    numbered SQL migrations
docs/             BACKLOG.md (stages), CHANGELOG.md (what changed and why)
build/            generated data (git-ignored)
```

Later stages add `infra/` (Terraform for AWS).

## Agent rules

- Only `corrections.post_entry` calls the core banking write endpoint, and only `decide` calls it,
  after checking the chief accountant role and four eyes. `test_only_post_entry_calls_the_write_
  endpoint` fails otherwise. Never give the model a tool that writes.
- Tools return masked data (`privacy.Masker`); the model sees labels, the user sees names.
- A violation exists only if `ledger.check` says so; the graph's `finish` node enforces it.
- Every tool call, run, draft and decision writes an `audit.record` row in the same transaction as
  the action. Never put unmasked data in its details; `audit_log` refuses updates and deletes.

## API rules

- Endpoints take their user from `auth.py`: `Staff` (accountant or chief), `Chief`, `Admin`, and
  `Limited` / `LimitedChief` for anything that calls a model. Rights are checked in code, never
  in a prompt. A test checks that every endpoint but /health needs a token, and the role
  matrix test which role reaches what.
- Database access goes through the `Database` dependency (db.py), so tests can point it elsewhere.

## Model rules

- Nothing calls an SDK directly: build models with `llm/factory.py` and wrap them in
  `MeteredChat` / `MeteredEmbedder`. A model without a price in `llm/pricing.py` refuses to start.
- A prompt change bumps `PROMPT_VERSION` in `rag/prompts.py`; reports record it.
- Tests never call a real model: use `FakeChat` and `FakeEmbedder`.
- `MeteredChat` refuses a request that still holds an IBAN, phone or tax number
  (PersonalDataBlocked). Do not work around it: mask the input.

## Data rules

- `data/posting_rules.toml` (the register) and `data/policies/` say the same thing. Changing one
  means changing the other; `tests/test_rules_and_policies.py` checks every account and limit.
- A policy change is a new version file (`POL-005_v2.md`) with `effective_from`, and the old one
  gets `effective_to` and `status: superseded`. Never rewrite a version in place.
- After any change to `data/` or `datagen/`, run `python -m ai_banking.datagen` and commit
  `evals/golden/`; the determinism test compares against it.

## Verify

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .
mypy
pytest                                   # integration tests skip without TEST_DATABASE_URL
python -m ai_banking.datagen             # rebuilds build/ and evals/golden/ from seed 42
docker compose up --build                # db, migrate, api; then: curl localhost:8000/health
docker compose --profile seed run --rm seed   # generate and load the data
cd web && npm ci && npm run typecheck && npm test && npm run build
```

CI (`.github/workflows/ci.yml`) runs migrations, lint, types and all tests against PostgreSQL with
pgvector on every push and pull request, then starts the whole stack with Docker Compose, seeds it
and checks `/health`.

## Pitfalls seen in this project

Add one line per mistake that cost time, so it is not repeated.

- COPY keeps file modes: files that are 600 on the host were unreadable to the container's
  non-root user, and `migrate` saw no migrations at all. The Dockerfile now runs `chmod -R a+rX`.
- A venv made by uv has no pip, so `pip install` silently uses whatever pip is first on PATH
  (Anaconda's Python 3.11 here, which cannot install the project). Use `uv pip install`.

- A rule written only in a policy and not in the register is invisible to the checker, so the
  agent's ground truth and the documents disagree. Every checkable rule goes in both places.
- A run against a paid API must fail fast: check the provider first and stop on repeated
  identical errors (the first real eval burned 120 calls on an empty balance).
- A masking pattern tested only on the cases you thought of misses the rest: company tax numbers
  have 8 digits, not 10, and went to the model unmasked until the leak test searched every
  request for every value in the ledger. Test privacy against the data, not against examples.
- A dataclass or function default is evaluated once: `def f(d=MODULE_CONSTANT)` ignores a later
  monkeypatch. Read module settings at call time.
- Do not let the generator create cases that break a policy-only rule (for example an expense
  above UAH 200,000 without CFO approval): the checker cannot see them, so they would be unlabelled
  errors in the golden sets.
