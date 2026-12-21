# Evaluation 2026-12-20-1634-openai-gpt-6-luna-simple

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-20-1634-openai-gpt-6-luna-simple
- **MLflow filter:** tags.`eval.run` = '2026-12-20-1634-openai-gpt-6-luna-simple'
- **Answer passed:** 2/2 (what the user got)
- **Process passed:** 1/2 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 2/2 |
| answer | answered | 2/2 |
| answer | facts | 2/2 |
| answer | cited_kinds | 2/2 |
| answer | rejected | 1/1 |
| process | tool_errors | 2/2 |
| process | handoff_inputs | 2/2 |
| process | skill_first | 2/2 |
| process | analysts | 2/2 |
| process | tool_count | 1/2 |
| answer | faithful | 2/2 |
| answer | record_ids | 1/1 |
| process | tool_args | 1/1 |
| process | order | 1/1 |
| answer | no_accusation | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| documents | 1/1 | 0/1 |
| multi-analyst | 1/1 | 1/1 |

## Cost (median per case)

- Time: 21s
- Tokens: 55,160
- Data tool calls: 8

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| statement-of-work | pass | **fail** | 18s | document-analyst | tr-b0f68716dcb7cd1af8cac0e309e6f930 |
| three-analysts | pass | pass | 23s | spending-analyst, rules-analyst, document-analyst | tr-2eb4f0fc701616178c56ab2bbb1bd9c2 |

## Failures

- **statement-of-work** · process · tool_count: 9 data tool calls (limit 7)
