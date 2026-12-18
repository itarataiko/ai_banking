# Changelog

Newest first. One entry per change: what changed and why.

## 2026-12-18 — Stage 1: skeleton

- FastAPI app with `GET /health`: answers 200 when PostgreSQL is reachable and pgvector is
  installed, 503 `degraded` otherwise, so Docker and load balancers can see the problem.
- Docker Compose with `pgvector/pgvector:pg17` and the API; migrations in `db/migrations/` run on
  first start of the database volume.
- CI: ruff, mypy (strict), pytest with a PostgreSQL + pgvector service, Docker image build.
- CLAUDE.md with the working rules and non-negotiables for coding agents.
