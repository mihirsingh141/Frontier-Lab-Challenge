# Evaluation 2026-12-13-2207-openai-gpt-6-luna-simple-multi

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Agents:** multi
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-13-2207-openai-gpt-6-luna-simple-multi
- **MLflow filter:** tags.`eval.run` = '2026-12-13-2207-openai-gpt-6-luna-simple-multi'
- **Answer passed:** 0/3 (what the user got)
- **Process passed:** 3/3 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 3/3 |
| answer | answered | 3/3 |
| answer | facts | 2/3 |
| answer | cited_kinds | 3/3 |
| process | tool_errors | 3/3 |
| process | handoff_inputs | 3/3 |
| process | skill_first | 3/3 |
| answer | faithful | 1/3 |
| answer | expectation | 2/3 |
| answer | no_accusation | 2/2 |
| answer | record_ids | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| long-task | 0/3 | 3/3 |

## Cost (median per case)

- Time: 85s
- Tokens: 194,224
- Data tool calls: 31

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| amendment-timeline | **fail** | pass | 85s | spending-analyst, document-analyst | tr-ef69f565ee35fccaa7a1f317d8896373 |
| portfolio-triage | **fail** | pass | 164s | spending-analyst, document-analyst, rules-analyst | tr-e0229384e733517b453f198f050888aa |
| side-by-side-review | **fail** | pass | 65s | spending-analyst, document-analyst, rules-analyst | tr-3eb24f5a578d9410863ea1cbf4ef4301 |

## Failures

- **amendment-timeline** · answer · facts: 7/8; missing: final due 0005
- **amendment-timeline** · answer · faithful: 8/11 supported; 'The elapsed calendar time from the final due date to signing was 57 days for sol': The arithmetic works: July 10, 2024 to 2024-09-05 is 57 days. But the records never link award 36C26124C0093 to solicitation 36C26124R0053. The SQL result also includes three unrelated awards. Amendment 0004 sets July 10 as the due date, but nothing shows it is the final due date, since later amendments could have changed it. | 'The elapsed calendar time from the final due date to signing was 7 days for soli': The 7 days is June 8 to June 15, 2022. The June 8 due date comes from amendment 0003, and the June 15 signing date belongs to contract 36C77622C0072. No cited record links that contract to solicitation 36C77622B0026. Nothing shows amendment 0003 set the final due date, since a later amendment could have moved it again. | 'The elapsed calendar time from the final due date to signing was 60 days for sol': The records don't support the claim. The amendment gives due dates for 36C24222R0118, with the last on 11/25/2022. The SQL result lists four other PIIDs and their signing dates, and nothing ties any of them to this solicitation. The records also give no due dates for the other three awards. So the "four intervals" and the "longest" ranking can't be computed from them.
- **portfolio-triage** · answer · expectation: The answer recommends 36C26124C0093 and 36C10D23C0005 as the first two, with the second chosen because of its solicitation/award mismatch. It does not pick 36C24223C0053, so it doesn't match the expectation.
- **side-by-side-review** · answer · faithful: 17/19 supported; 'At 24 months, contract 36C24223C0053 had $7,917,175.18 obligated, representing 5': The "98.9% had growth at or below this award's rate" figure is stated correctly. The other numbers match the records: $7,917,175.18, $4,996,058.21, 58.5%, 285 peers and a 3.2% median. The problem is the "similar awards" label. The records define peers as awards with the same NAICS code and an original obligation between half and double this award's. The claim doesn't state those criteria, so the reader can't tell what "similar" means. | 'The revised statement of work for solicitation 36C26124R0053 lists porous-materi': The records list Task 5 items in Room 111 (fire extinguisher cabinets, GFI outlets, data port plugs, corner guards, and a fire strobe horn repair). They never say these items were removed during demolition. That is an unsupported inference. The other listed tasks do match the records.
