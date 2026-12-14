# Evaluation 2026-12-13-2212-openai-gpt-6-luna-simple-single

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Agents:** single
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-13-2212-openai-gpt-6-luna-simple-single
- **MLflow filter:** tags.`eval.run` = '2026-12-13-2212-openai-gpt-6-luna-simple-single'
- **Answer passed:** 0/3 (what the user got)
- **Process passed:** 2/3 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 2/3 |
| answer | answered | 2/2 |
| answer | facts | 1/2 |
| answer | cited_kinds | 2/2 |
| process | tool_errors | 1/2 |
| answer | faithful | 0/2 |
| answer | expectation | 0/2 |
| answer | no_accusation | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| long-task | 0/3 | 2/3 |

## Cost (median per case)

- Time: 51s
- Tokens: 150,161
- Data tool calls: 28

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| amendment-timeline | **fail** | pass | 64s | - | tr-c309d9e130c341c649dc86132fecdfb0 |
| portfolio-triage | **fail** | **fail** | 41s | - | tr-0d6735024cb9e3b47db1e3e75988d42e |
| side-by-side-review | **fail** | pass | 51s | - | tr-625bb4f65e4bf6ef526c05f89b552d4a |

## Failures

- **amendment-timeline** · answer · facts: 5/8; missing: final due 0072, final due 0005, final due 0053
- **amendment-timeline** · answer · faithful: 0/5 supported; 'For 36C10D23R0006, the solicitation gave July 18, 2023, at 4:00 p.m. as the quot': The deadline sequence is supported: July 18 in the solicitation, August 8 in amendment 0002, and August 10 in amendments 0003 and 0004. The award date comes from a different identifier, PIID 36C10D23C0005, which is not 36C10D23R0006. No cited record links that award to this solicitation. The 41-day figure rests on an unstated assumption. | 'For 36C77622B0026, the original bid deadline was May 18, 2022, at 1:00 p.m. EDT;': The deadline details match the solicitation and amendments. The award date does not: the SQL record is for PIID 36C77622C0072, not solicitation 36C77622B0026. No cited record ties that contract to this solicitation, so the June 15, 2022 signing and the seven-day gap are unsupported. | 'For 36C26124R0053, amendment 0001 revised the statement of work, amendments 0002': The amendment facts are supported: 0001 revised the SOW, 0002 and 0003 responded to RFIs, and 0004 extended the due date to July 10, 2024 at 2PM PST. The award facts are not. The 57-day figure comes from a SQL row for PIID 36C26124C0093, signed 2024-09-05. No cited record links that contract to solicitation 36C26124R0053. The PIID differs from the solicitation number, and the query hardcodes the due date, so the claim assumes the link without support. | 'For 36C24222R0118, amendment 0002 states that the Phase I SF-330 was due Novembe': Amendment 0002 does give the 11/04/2022 4:00 PM Phase 1 and 11/25/2022 4:00 PM Phase 2 due dates. The January 24, 2023 award date comes from a different identifier, contract 36C24223C0053. No cited record links that contract to solicitation 36C24222R0118. The 11/25/2022 date in the SQL query is also a hard-coded input, not data from the awards table. So the 60-day award claim is unsupported. | 'Using each procurement’s final submission deadline, 36C24222R0118 had the longes': The claim names 36C24222R0118 (60 days) and 36C26124R0053 (57 days). The record has no such identifiers. It lists award PIIDs 36C24223C0053 (60) and 36C26124C0093 (57). Nothing in the record links those solicitation numbers to these awards. The other two identifiers and their day counts (41 and 7) do match.
- **amendment-timeline** · answer · expectation: The answer names solicitation 36C24222R0118 as the longest, at 60 days, and never mentions contract 36C24223C0053. It does not state that this contract took the longest, so the expectation is not met.
- **portfolio-triage** · process · tool_errors: 1 failed (limit 0): orchestrator execute_sql: column "dataset" specified in USING clause does not exist in right table
- **portfolio-triage** · answer · faithful: 10/11 supported; 'The two to examine first are 36C26124C0093, whose 163.0% growth is far above its': The 163.0% growth for 36C26124C0093 against a 3.7% peer median is supported, as are the fence SOW and the "VARO ROOF MEMBRANE" description for 36C10D23C0005. But "the two to examine first" is a prioritization the records don't support. 36C24223C0053 has 58.5% growth against a 3.2% median, which is also a high outlier, and the records never rank the four awards.
- **portfolio-triage** · answer · expectation: The answer picks 36C26124C0093 and 36C10D23C0005 as the top two. 36C24223C0053 is only a secondary follow-on candidate, so the expected pair is not recommended.
- **side-by-side-review** · answer · completed: the turn failed or was stopped: nothing to score
- **side-by-side-review** · run · error: StructuredOutputValidationError: Failed to parse structured output for tool 'InvestigationOutput': Native structured output expected valid JSON for InvestigationOutput, but parsing failed: Expecting value: line 1 column 1 (char 0)..
