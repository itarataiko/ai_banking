FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    AI_BANKING_ROOT=/app

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .
# Migrations, the chart of accounts, the posting rules and the policy sources.
COPY db ./db
COPY data ./data
# The evaluation reports, for the admin's quality view.
COPY evals/reports ./evals/reports
# COPY keeps the files' modes from the build context; 600 files would be unreadable to `app`.
RUN chmod -R a+rX /app/db /app/data /app/evals

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
CMD ["uvicorn", "ai_banking.main:app", "--host", "0.0.0.0", "--port", "8000"]
