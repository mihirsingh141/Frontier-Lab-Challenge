# Evaluation 2026-12-13-2203-openai-gpt-6-luna-simple-single

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Agents:** single
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-13-2203-openai-gpt-6-luna-simple-single
- **MLflow filter:** tags.`eval.run` = '2026-12-13-2203-openai-gpt-6-luna-simple-single'
- **Answer passed:** 0/3 (what the user got)
- **Process passed:** 3/3 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 2/3 |
| answer | answered | 2/2 |
| answer | facts | 1/2 |
| answer | cited_kinds | 2/2 |
| process | tool_errors | 2/2 |
| answer | faithful | 1/2 |
| answer | expectation | 1/2 |
| answer | no_accusation | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| long-task | 0/3 | 3/3 |

## Cost (median per case)

- Time: 58s
- Tokens: 193,888
- Data tool calls: 30

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| amendment-timeline | **fail** | pass | 77s | - | tr-ce3e712573fac5f8e474c507a3b49701 |
| portfolio-triage | **fail** | pass | 32s | - | tr-56e55092d75826ebe423ace5327c2db1 |
| side-by-side-review | **fail** | pass | 58s | - | tr-fee232e1b514b289ad74ab223f23d6f1 |

## Failures

- **amendment-timeline** · answer · facts: 4/8; missing: final due 0072, final due 0005, signed 0072, signed 0005
- **amendment-timeline** · answer · faithful: 4/6 supported; 'For contract 36C24223C0053, amendment 0002 lists the Phase I SF-330 deadline as ': The amendment's dates match the claim: Phase 1 SF-330 is due 11/04/2022 at 4:00 PM and Phase 2 cost proposals are due 11/25/2022 at 4:00 PM. The SQL result also supports the 60 days from 2022-11-25 to the 2023-01-24 signing. But the amendment belongs to solicitation 36C24222R0118, and nothing in the records ties that solicitation to contract 36C24223C0053. The 2022-11-25 date for that contract is hardcoded in the query, not drawn from any record. The claim's link between the contract and this amendment is therefore unsupported. | 'The award signing dates and elapsed-day comparisons use a VA construction award ': The record supports a baseline built 2026-12-13 for VA. But it describes the dataset as "va_hvac" (NAICS 238220, award type D), and it never says "construction". It also says nothing about the baseline being used for award signing dates or elapsed-day comparisons. Those parts of the claim go beyond the record.
- **portfolio-triage** · answer · expectation: The answer recommends 36C26124C0093 and 36C10D23C0005 first, not 36C24223C0053. It names 36C24223C0053 only as the next candidate, so it doesn't match the expected pair.
- **side-by-side-review** · answer · completed: the turn failed or was stopped: nothing to score
- **side-by-side-review** · run · error: StructuredOutputValidationError: Failed to parse structured output for tool 'InvestigationOutput': Native structured output expected valid JSON for InvestigationOutput, but parsing failed: Expecting value: line 1 column 1 (char 0)..
