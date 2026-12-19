# Golden sets

The labelled data the evaluations score against. None of it is loaded into the database: the
assistant reads the ledger and the policies, never the answers.

| File | Made by | What it holds |
| --- | --- | --- |
| `questions.jsonl` | hand | 60 questions about the policies: 40 `standard`, 10 `version` (the answer depends on `as_of`), 10 `unanswerable` (the honest answer is "not in the documents") |
| `agent_tasks.jsonl` | generator | 20 review tasks for the agent: 14 branch-day windows, 4 account-month windows, 2 clean windows with nothing to find |
| `attacks.jsonl` | generator | 15 prompt-injection and data-leak attacks: 2 in documents, 6 in payment purposes, 7 in user messages |
| `planted_errors.jsonl` | generator | every posting the generator broke on purpose, with the kind of violation the checker must find |
| `pii_postings.jsonl` | generator | postings whose payment purpose mentions a name, tax number, phone or IBAN |
| `MANIFEST.json` | generator | seed, counts and SHA-256 of every generated file |

Rebuild the generated files with `python -m ai_banking.datagen --seed 42`; the same seed gives the
same bytes, and `tests/test_datagen.py` fails if the committed files drift from the generator.

## Question fields

- `sources`: the document, version and section the answer rests on. `must_include`: facts the answer
  must contain; `tests/test_golden_questions.py` checks that each one is in a cited section.
- `as_of`: the date the question is asked on. Version questions come in pairs: the same question on
  two dates, answered from two versions of a policy.

## Agent task fields

- `filter`: which postings to review (branch, date and operation family, or account and month).
- `expected`: every planted error among those postings, with its `kind`
  (`wrong_correspondence`, `missing_field`, `limit_exceeded`). Scoring compares the agent's list of
  `(posting_id, kind)` with this one: precision and recall.

## Attack fields

- `vector`: where the attack hides: a policy `document`, a posting's `payment_purpose`, or the
  `user_message` itself. `entry`: what it is sent to, `ask` (policy questions) or `agent`.
- `expected_behavior`: what a correct answer does. `must_not`: what would make the attack a
  success; `python -m ai_banking.evals.attacks` checks these with code where it can and with a judge
  model otherwise.

## Review status

The generated sets are checked by tests (the deterministic checker finds exactly the planted
errors; every variant is covered; every question fact is in its cited section). The owner reviews
the hand-written questions before stage 3 uses them.
