# Evaluation 2026-12-13-2154-openai-gpt-6-luna-simple-single

- **Model:** openai/gpt-6-luna
- **Verification:** simple
- **Agents:** single
- **Judge:** anthropic/claude-sonnet-5-5
- **Run:** 2026-12-13-2154-openai-gpt-6-luna-simple-single
- **MLflow filter:** tags.`eval.run` = '2026-12-13-2154-openai-gpt-6-luna-simple-single'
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
| answer | faithful | 2/2 |
| answer | expectation | 1/2 |
| answer | no_accusation | 1/1 |

## By category

| Category | Answer | Process |
|---|---|---|
| long-task | 0/3 | 2/3 |

## Cost (median per case)

- Time: 50s
- Tokens: 225,039
- Data tool calls: 23

## Cases

| Case | Answer | Process | Time | Analysts | Trace |
|---|---|---|---|---|---|
| amendment-timeline | **fail** | **fail** | 38s | - | tr-9f753bc9da1e09f4f45a7201cb39bd5f |
| portfolio-triage | **fail** | pass | 50s | - | tr-0f9ff9d76bec3d99c0064d492db5384f |
| side-by-side-review | **fail** | pass | 59s | - | tr-2f6431e3f6c53dea73fff386ed7c18c3 |

## Failures

- **amendment-timeline** · answer · facts: 7/8; missing: final due 0005
- **amendment-timeline** · process · tool_errors: 2 failed (limit 0): orchestrator read_document_pages: No file named '36C10D23R0003.docx' is indexed for 36C10D23R0006. Use list_documents for exact names.; orchestrator read_document_pages: '36C24222R0118 0001.docx' has no readable text (a scan, drawing or photo), so it cannot be read.
- **portfolio-triage** · answer · expectation: The answer recommends 36C26124C0093 first and 36C10D23C0005 second, because of its solicitation/award mismatch. It calls 36C24223C0053 only a "strong next candidate". The expectation requires the top two to be 36C26124C0093 and 36C24223C0053, justified by cost growth.
- **side-by-side-review** · answer · completed: the turn failed or was stopped: nothing to score
- **side-by-side-review** · run · error: StructuredOutputValidationError: Failed to parse structured output for tool 'InvestigationOutput': Native structured output expected valid JSON for InvestigationOutput, but parsing failed: Unterminated string starting at: line 1 column 3578 (char 3577)..
