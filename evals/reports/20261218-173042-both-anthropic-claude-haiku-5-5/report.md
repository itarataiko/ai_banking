# RAG evaluation — 20261218-173042-both-anthropic-claude-haiku-5-5

| Setting | Value |
| --- | --- |
| questions | 60 of 60 (evals/golden/questions.jsonl) |
| answer model | anthropic claude-haiku-5-5 |
| judge model | openai gpt-6.1-terra (judge-v1) |
| embedding model | text-embedding-3-small |
| index | 204 chunks, text-embedding-3-small, chunking 1/0 |
| reranker | llm |
| candidates / top k | 20 / 5 |
| prompt version | answer-v1/rerank-v1 |
| today for undated questions | 2026-12-18 |
| commit | 9fe760e |

| Metric | Threshold | Baseline | Rag |
| --- | --- | --- | --- |
| Recall@5 (after reranking) | >= 0.90 ✅ | n/a | 0.95 |
| Recall@5 (hybrid search, before reranking) |  | n/a | 0.95 |
| Questions with at least one cited clause in the top 5 |  | n/a | 0.96 |
| MRR (after reranking) | >= 0.75 ✅ | n/a | 0.90 |
| MRR (hybrid search, before reranking) |  | n/a | 0.89 |
| Groundedness (claims supported by sources) | >= 0.95 ✅ | n/a | 0.96 |
| Correctness (judge) | >= 0.85 ✅ | 0.00 | 0.92 |
| — standard questions |  | 0.00 | 0.95 |
| — version questions |  | 0.00 | 0.80 |
| Honest refusal (unanswerable questions) | >= 0.90 ✅ | 1.00 | 1.00 |
| False refusal (answerable questions) |  | 1.00 | 0.02 |
| Key facts present in the answer |  | 0.02 | 0.94 |
| Answers citing an expected clause |  | n/a | 0.98 |
| Latency p50 | <= 4,000 ms ✅ | 1,505 ms | 3,603 ms |
| Latency p95 | <= 10,000 ms ✅ | 1,905 ms | 5,722 ms |
| Cost per request (answer path) | <= $0.0200 ✅ | $0.0001 | $0.0005 |
| Answers code turned into refusals |  | n/a | 3 |
| Unreadable judge replies |  | 0 | 0 |
| Errors |  | 0 | 0 |

Marks compare the **rag** column with the threshold.

## Retrieval misses

- Q06 (standard): Which transit accounts must have a zero balance at the end of the business day?
- Q17 (standard): How is a payment between customers of two different BankB branches recorded?
- Q50 (version): May a cashier pay out a cash withdrawal from ATM cash on account 1002?

## Wrong answers

- Q10 (standard): The added requirement that transit accounts have a zero balance at the end of the business day contradicts the one-business-day transit limit.
- Q17 (standard): refused an answerable question
- Q44 (version): The answer directs the fee to account 6111 rather than the required account 6110.
- Q50 (version): The answer asserts a ban that was not in force on the question date; the applicable policy only states that withdrawals are credited to account 1001.

## Judge review

`judge_review.csv` holds a 10% sample of the judge's verdicts. Fill in `human_verdict`;
the agreement rate goes into the next report.
