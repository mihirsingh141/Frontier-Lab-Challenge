# Evaluation 2026-12-12-2314-openai-gpt-6-luna-simple

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-12-2314-openai-gpt-6-luna-simple
- **MLflow filter:** tags.`eval.run` = '2026-12-12-2314-openai-gpt-6-luna-simple'
- **Answer passed:** 0/1 (what the user got)
- **Process passed:** 1/1 (how the agents got there)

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
| process | forbidden_tools | 1/1 |
| process | tool_count | 1/1 |
| answer | faithful | 0/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| spending-lookup | 0/1 | 1/1 |

## Cost (median per case)

- Time: 19s
- Tokens: 23,213
- Data tool calls: 2

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| top-five-by-obligation | **fail** | pass | 19s | spending-analyst | tr-90491635db66dd359173278db8a0ff01 |

## Failures

- **top-five-by-obligation** · answer · faithful: 5/6 supported; 'The VA construction baseline covers Department of Veterans Affairs awards classi': The record supports the agency, NAICS 236220, award type D and the date range. It says nothing about ranking by cumulative total_obligation rather than contract ceiling, so that part is unsupported.
