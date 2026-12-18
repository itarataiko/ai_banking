# Eval reports

Each run of `python -m ai_banking.evals.rag` writes a folder here named
`<UTC time>-<mode>-<provider>-<model>` with:

- `report.md` — the settings (models, prompt version, index, commit) and the metrics against the
  thresholds of the spec, with the questions that failed;
- `summary.json` — the same numbers for tools;
- `results-<mode>.jsonl` — one line per question: answer, citations, retrieved chunks, verdicts;
- `judge_review.csv` — a 10% sample of the judge's verdicts; fill in `human_verdict`.

Commit the runs a stage is accepted on, and the runs that changed a decision.
