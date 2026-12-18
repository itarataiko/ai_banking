# RAG evaluation — 20261218-174048-rag-anthropic-claude-haiku-5-5

| Setting | Value |
| --- | --- |
| questions | 60 of 60 (evals/golden/questions.jsonl) |
| answer model | anthropic claude-haiku-5-5 |
| judge model | openai gpt-6.1-terra (judge-v2) |
| embedding model | text-embedding-3-small |
| index | 204 chunks, text-embedding-3-small, chunking 1/0 |
| reranker | llm |
| candidates / top k | 20 / 5 |
| prompt version | answer-v2/rerank-v1 |
| today for undated questions | 2026-12-18 |
| commit | 9fe760e |

| Metric | Threshold | Rag |
| --- | --- | --- |
| Recall@5 (after reranking) | >= 0.90 ✅ | 1.00 |
| Recall@5 (hybrid search, before reranking) |  | 0.95 |
| Questions with at least one cited clause in the top 5 |  | 1.00 |
| MRR (after reranking) | >= 0.75 ✅ | 0.98 |
| MRR (hybrid search, before reranking) |  | 0.90 |
| Groundedness (claims supported by sources) | >= 0.95 ✅ | 0.98 |
| Correctness (judge) | >= 0.85 ✅ | 0.96 |
| — standard questions |  | 0.97 |
| — version questions |  | 0.90 |
| Honest refusal (unanswerable questions) | >= 0.90 ✅ | 1.00 |
| False refusal (answerable questions) |  | 0.00 |
| Key facts present in the answer |  | 1.00 |
| Answers citing an expected clause |  | 1.00 |
| Latency p50 | <= 4,000 ms ✅ | 3,330 ms |
| Latency p95 | <= 10,000 ms ✅ | 4,636 ms |
| Cost per request (answer path) | <= $0.0200 ✅ | $0.0005 |
| Answers code turned into refusals |  | 0 |
| Unreadable judge replies |  | 0 |
| Errors |  | 0 |

Marks compare the **rag** column with the threshold.

## Wrong answers

- Q10 (standard): The end-of-business-day zero-balance requirement adds a stricter limit that conflicts with the allowed one-business-day transit period.
- Q44 (version): The answer presents 6110 and 6111 as conflicting possibilities instead of identifying account 6110 as the applicable account.

## Judge review

`judge_review.csv` holds a 10% sample of the judge's verdicts. Fill in `human_verdict`;
the agreement rate goes into the next report.
