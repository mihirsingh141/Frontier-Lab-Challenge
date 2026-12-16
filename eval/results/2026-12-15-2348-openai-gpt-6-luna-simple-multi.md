# Evaluation 2026-12-15-2348-openai-gpt-6-luna-simple-multi

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Agents:** multi
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-15-2348-openai-gpt-6-luna-simple-multi
- **MLflow filter:** tags.`eval.run` = '2026-12-15-2348-openai-gpt-6-luna-simple-multi'
- **Answer passed:** 1/1 (what the user got)
- **Process passed:** 0/1 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 1/1 |
| answer | answered | 1/1 |
| answer | facts | 1/1 |
| answer | cited_kinds | 1/1 |
| answer | rejected | 1/1 |
| process | tool_errors | 1/1 |
| process | handoff_inputs | 1/1 |
| process | skill_first | 1/1 |
| process | analysts | 1/1 |
| process | tool_count | 0/1 |
| answer | faithful | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| documents | 1/1 | 0/1 |

## Cost (median per case)

- Time: 21s
- Tokens: 49,411
- Data tool calls: 8

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| statement-of-work | pass | **fail** | 21s | document-analyst | tr-7a6e773392c769bc8a39f1e129dfb0e6 |

## Failures

- **statement-of-work** · process · tool_count: 8 data tool calls (limit 7)
