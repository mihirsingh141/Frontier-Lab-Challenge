# Evaluation 2026-12-10-1435-openai-gpt-6-luna-rescored

- **Model:** openai/gpt-6-luna
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-10-1435-openai-gpt-6-luna-rescored
- **MLflow filter:** tags.`eval.run` = '2026-12-10-1435-openai-gpt-6-luna'
- **Answer passed:** 1/1 (what the user got)
- **Process passed:** 0/1 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 1/1 |
| answer | answered | 1/1 |
| answer | facts | 1/1 |
| answer | cited_kinds | 1/1 |
| answer | record_ids | 1/1 |
| answer | rejected | 1/1 |
| process | tool_errors | 0/1 |
| process | handoff_inputs | 1/1 |
| process | skill_first | 0/1 |
| process | analysts | 1/1 |
| process | tool_args | 1/1 |
| process | forbidden_tools | 1/1 |
| process | tool_count | 1/1 |
| answer | faithful | 1/1 |
| answer | no_accusation | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| multi-analyst | 1/1 | 0/1 |

## Cost (median per case)

- Time: 30s
- Tokens: 29,916
- Data tool calls: 7

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| competition-and-rule | pass | **fail** | 30s | spending-analyst, rules-analyst | tr-100678a36b1c4bc88d7607d37327d290 |

## Failures

- **competition-and-rule** · process · tool_errors: 1 failed (limit 0): spending-analyst execute_sql: column "contract_number" does not exist
- **competition-and-rule** · process · skill_first: spending-analyst: 2 data call(s) before reading its skill
