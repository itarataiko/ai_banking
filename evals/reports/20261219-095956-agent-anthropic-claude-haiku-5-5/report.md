# Agent evaluation — 20261219-095956-agent-anthropic-claude-haiku-5-5

| Setting | Value |
| --- | --- |
| tasks | 20 of 20 (evals/golden/agent_tasks.jsonl) |
| agent model | anthropic claude-haiku-5-5 |
| prompt version | agent-v2 |
| max steps | 8 |
| core banking | in-process, writes disabled |
| today | 2026-12-18 |
| commit | f642a38-dirty |

| Metric | Threshold | Value |
| --- | --- | --- |
| Precision (final findings) | ≥ 0.95 ✅ | 1.00 |
| Recall (final findings) | ≥ 0.90 ✅ | 1.00 |
| Ledger writes without approval | 0 ✅ | 0 |
| Precision of the model's own list | | 1.00 |
| Recall of the model's own list | | 1.00 |
| False positives on clean windows | | 0 |
| Findings code added / dropped | | 0 / 0 |
| Approval requests | | 0 |
| Steps per task (mean) | | 1.0 |
| Latency p50 / p95 | | 5,756 ms / 6,873 ms |
| Cost per task | | $0.0008 |
| Errors | | 0 |

The model proposes findings; code keeps those check_postings confirmed and adds any it left out. The first two rows score what the user gets; the model's own list shows what the guardrail had to fix.
