# Evaluation 2026-12-15-2307-openai-gpt-6-luna-simple-multi

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Agents:** multi
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-15-2307-openai-gpt-6-luna-simple-multi
- **MLflow filter:** tags.`eval.run` = '2026-12-15-2307-openai-gpt-6-luna-simple-multi'
- **Answer passed:** 3/3 (what the user got)
- **Process passed:** 2/3 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 3/3 |
| answer | answered | 3/3 |
| answer | facts | 3/3 |
| answer | cited_kinds | 3/3 |
| answer | rejected | 3/3 |
| process | tool_errors | 3/3 |
| process | handoff_inputs | 3/3 |
| process | skill_first | 3/3 |
| process | analysts | 3/3 |
| process | forbidden_tools | 1/1 |
| process | tool_count | 2/3 |
| answer | faithful | 3/3 |
| process | order | 1/1 |
| answer | no_accusation | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| spending-lookup | 1/1 | 1/1 |
| multi-analyst | 1/1 | 0/1 |
| documents | 1/1 | 1/1 |

## Cost (median per case)

- Time: 15s
- Tokens: 34,530
- Data tool calls: 6

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| award-dates-and-amounts | pass | pass | 9s | spending-analyst | tr-31fca253a2dc1c032af6bd93dccee1cc |
| growth-and-scope | pass | **fail** | 47s | spending-analyst, document-analyst | tr-27133eee6420ec967c13fd9a0c399589 |
| statement-of-work | pass | pass | 15s | document-analyst | tr-13c3324aef9f076f6a4b134796ec65f6 |

## Failures

- **growth-and-scope** · process · tool_count: 18 data tool calls (limit 12)
