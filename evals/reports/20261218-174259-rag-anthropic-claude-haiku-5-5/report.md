# RAG evaluation — 20261218-174259-rag-anthropic-claude-haiku-5-5

| Setting | Value |
| --- | --- |
| questions | 60 of 60 (evals/golden/questions.jsonl) |
| answer model | anthropic claude-haiku-5-5 |
| judge model | openai gpt-6.1-terra (judge-v2) |
| embedding model | text-embedding-3-small |
| index | 204 chunks, text-embedding-3-small, chunking 1/0 |
| reranker | none |
| candidates / top k | 20 / 5 |
| prompt version | answer-v2/rerank-v1 |
| today for undated questions | 2026-12-18 |
| commit | 9fe760e |

| Metric | Threshold | Rag |
| --- | --- | --- |
| Recall@5 (after reranking) | >= 0.90 ✅ | 0.95 |
| Recall@5 (hybrid search, before reranking) |  | 0.95 |
| Questions with at least one cited clause in the top 5 |  | 0.98 |
| MRR (after reranking) | >= 0.75 ✅ | 0.89 |
| MRR (hybrid search, before reranking) |  | 0.90 |
| Groundedness (claims supported by sources) | >= 0.95 ✅ | 0.97 |
| Correctness (judge) | >= 0.85 ✅ | 0.94 |
| — standard questions |  | 0.95 |
| — version questions |  | 0.90 |
| Honest refusal (unanswerable questions) | >= 0.90 ✅ | 1.00 |
| False refusal (answerable questions) |  | 0.00 |
| Key facts present in the answer |  | 0.97 |
| Answers citing an expected clause |  | 0.98 |
| Latency p50 | <= 4,000 ms ✅ | 1,985 ms |
| Latency p95 | <= 10,000 ms ✅ | 3,929 ms |
| Cost per request (answer path) | <= $0.0200 ✅ | $0.0003 |
| Answers code turned into refusals |  | 1 |
| Unreadable judge replies |  | 0 |
| Errors |  | 0 |

Marks compare the **rag** column with the threshold.

## Retrieval misses

- Q06 (standard): Which transit accounts must have a zero balance at the end of the business day?
- Q17 (standard): How is a payment between customers of two different BankB branches recorded?
- Q33 (standard): May a salary be posted straight from expense account 7300 to an employee's account?
- Q35 (standard): How is an erroneous posting corrected?
- Q42 (version): An individual wants to withdraw UAH 120,000 in cash. Does the withdrawal need approval?

## Wrong answers

- Q17 (standard): The answer incorrectly says the entries are unspecified rather than giving the required 3900 and 3901 branch entries.
- Q35 (standard): The answer omits the requirement that the Chief Accountant approve the correction.
- Q44 (version): The answer gives conflicting accounts rather than identifying 6110 as the account to be credited.

## Judge review

`judge_review.csv` holds a 10% sample of the judge's verdicts. Fill in `human_verdict`;
the agreement rate goes into the next report.
