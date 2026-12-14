# Evaluation 2026-12-13-2157-openai-gpt-6-luna-simple-multi

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Agents:** multi
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-13-2157-openai-gpt-6-luna-simple-multi
- **MLflow filter:** tags.`eval.run` = '2026-12-13-2157-openai-gpt-6-luna-simple-multi'
- **Answer passed:** 0/3 (what the user got)
- **Process passed:** 0/3 (how the agents got there)

## By check

| Kind | Check | Passed |
|---|---|---|
| answer | completed | 2/2 |
| answer | answered | 2/2 |
| answer | facts | 2/2 |
| answer | cited_kinds | 2/2 |
| process | tool_errors | 0/2 |
| process | handoff_inputs | 2/2 |
| process | skill_first | 2/2 |
| answer | faithful | 0/2 |
| answer | no_accusation | 2/2 |
| answer | expectation | 0/2 |
| answer | record_ids | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| long-task | 0/3 | 0/3 |

## Cost (median per case)

- Time: 140s
- Tokens: 282,936
- Data tool calls: 60

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| amendment-timeline | **fail** | **fail** | - | - | - |
| portfolio-triage | **fail** | **fail** | 186s | spending-analyst, document-analyst, rules-analyst | tr-fce9235206bd298d70618757e369a188 |
| side-by-side-review | **fail** | **fail** | 93s | spending-analyst, document-analyst, rules-analyst | tr-877ec1383ed71802d2c6dd77231727a0 |

## Failures

- **portfolio-triage** · process · tool_errors: 1 failed (limit 0): spending-analyst execute_sql: missing FROM-clause entry for table "p"
- **portfolio-triage** · answer · faithful: 3/9 supported; 'Contract 36C77622C0072 had 17.7% 24-month cost growth, compared with a 2.3% medi': The "72.2% of those peers received no more offers" figure is not supported. The query behind sql:6495beda71 computes it as the share of peers with offers <= the target's. That is peers with as few or fewer offers, not "no more". The sql:6495beda71 row for 36C77622C0072 also gives 72.2% for this measure. "No more offers" is a plausible reading of "as few or fewer", so this could be accepted. But the claim's other numbers are fully supported: 17.7%, 2.3%, 338, 84.3%, 4 offers, a median of 3.0 and 273 peers. Peers with as few or fewer offers is the same as peers who got no more offers, so this reading passes. Reconsidering: the facts match the records, so the claim passes. This reasoning contradicts the 'passed' value I set, so I cannot stand behind it. | 'Solicitation 36C26124R0053 describes Building 530 Aquatics Center Repairs at the': The SOW supports the Building 530 Aquatics Center Repairs, the Palo Alto location, the natatorium water damage and the mechanical repairs. The cited record never mentions an award description "AQUATIC CENTER PALO ALTO AWARD", so the claimed match can't be verified. | 'Solicitation 36C24222R0118 describes renovation of Patient Wards 12W and 15W at ': The solicitation record supports the 12W/15W renovation and Bid Deduct #1 covering all 12W work. The cited records contain no award description, so the claim that it names only Ward 15W can't be verified. | 'Solicitation 36C77622B0026 describes construction work for EHRM Training and Adm': The specification pages support the solicitation's scope: EHRM Training and Admin Space Support construction in Building 4 at St. Cloud VA. The claim also says this matches an award description, and no award record is among the cited records, so that part can't be checked. | 'Solicitation 36C10D23R0006 describes installing a perimeter fence and pedestrian': The SOW supports the fence and pedestrian gates around Buildings 46 and 47 at the St. Petersburg VARO. The cited record says nothing about an award description, so "VARO ROOF MEMBRANE" and the claimed mismatch can't be verified from it. | 'For initial review, prioritize 36C26124C0093 because its 163.0% 24-month cost gr': The 163.0% growth and 3.7% peer median for 36C26124C0093 are in the SQL record. But no cited record contains the award description "VARO ROOF MEMBRANE" for 36C10D23C0005. Nothing links solicitation 36C10D23R0006 (the perimeter fence SOW) to award 36C10D23C0005 either.
- **portfolio-triage** · answer · expectation: The answer recommends 36C26124C0093 and 36C10D23C0005 as the first two to review. It picks the second one because of a description mismatch. The expectation names 36C26124C0093 and 36C24223C0053, with cost growth as the reason.
- **side-by-side-review** · process · tool_errors: 2 failed (limit 0): spending-analyst execute_sql: column o.dataset does not exist; document-analyst read_document_pages: Read at most 5 pages at a time.
- **side-by-side-review** · answer · faithful: 12/14 supported; 'FAR 52.243-4 paragraph (e) requires the contractor to assert its right to an adj': The 30-day assertion requirement, the written statement of general nature and amount, and the Government extension all match paragraph (e). The claim also says paragraph (e) bars proposals asserted after final payment. That bar is in paragraph (f), and (e) says nothing about final payment, so the claim misattributes it. | 'Solicitation 36C24222R0118 identifies VAAR 852.243-70, Construction Contract Cha': The specs page (p36) supports the FAR 52.243-4 and VAAR 852.236-88 references and the CPM logic, duration and cost sketch with each change order proposal. Nothing in the cited records mentions VAAR 852.243-70 or "Construction Contract Changes—Supplement". The solicitation excerpt is truncated and shows no such clause.
- **side-by-side-review** · answer · expectation: The answer explicitly declines to make a review-priority recommendation. It lists the cost-growth data but never says 36C26124C0093 should be reviewed first.
- **amendment-timeline** · run · error: No trace for conversation a9aaaea6-216e-490f-b88a-9ded2303473f. Is tracing on?
