# Evaluation 2026-12-12-2313-openai-gpt-6-luna-simple

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-12-2313-openai-gpt-6-luna-simple
- **MLflow filter:** tags.`eval.run` = '2026-12-12-2313-openai-gpt-6-luna-simple'
- **Answer passed:** 4/5 (what the user got)
- **Process passed:** 5/5 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 5/5 |
| answer | answered | 5/5 |
| answer | facts | 5/5 |
| answer | cited_kinds | 5/5 |
| answer | rejected | 5/5 |
| process | tool_errors | 5/5 |
| process | handoff_inputs | 5/5 |
| process | skill_first | 5/5 |
| process | analysts | 5/5 |
| process | forbidden_tools | 3/3 |
| process | tool_count | 5/5 |
| answer | faithful | 4/5 |
| answer | no_accusation | 3/3 |

## By category

| Category | Answer | Process |
|---|---|---|
| spending-comparison | 3/3 | 3/3 |
| spending-lookup | 1/2 | 2/2 |

## Cost (median per case)

- Time: 13s
- Tokens: 18,484
- Data tool calls: 1

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| competition-vs-peers | pass | pass | 13s | spending-analyst | tr-9be6b3442f5d9ba233cabb93dc15e03c |
| growth-vs-peers | pass | pass | 11s | spending-analyst | tr-16838cc3a129648f835f53a672a8a3d2 |
| largest-growth | pass | pass | 18s | spending-analyst | tr-78e940693ddfdc09f69e9eac41496727 |
| single-offer-count | pass | pass | 21s | spending-analyst | tr-c6499ccbc14cc47126592837670a7857 |
| top-five-by-obligation | **fail** | pass | 13s | spending-analyst | tr-4d49a6d8b8adb09c0e964f71e3ebd697 |

## Failures

- **top-five-by-obligation** · answer · faithful: 5/6 supported; 'The ranking uses total obligations across awards in a baseline built at 2026-12-': The record only gives the baseline's built_at timestamp, which matches the claim. It says nothing about a ranking or about using total obligations across awards, so that part of the claim is unsupported.
