# Contract Review Assistant: Problem and Plan

*Frontier Labs Build Challenge. Draft of 2026-12-08. Due 2026-12-15, target 2026-12-14.*

## Problem

Contract reviewers can't examine every award closely. The evidence for one review is spread across spending records, solicitation files and regulations.

This assistant flags which awards deserve attention and assembles a cited review packet for a person to judge. It does **not** detect fraud or make decisions.

- **User (assumption):** an analyst on an agency's acquisition oversight team.
- **Expected impact:** less time gathering evidence, more consistent reviews. To measure: time one review by hand and compare.
- **Scope:** VA construction contracts (NAICS 236220).

## Example queries

- "Review contract 36C77624C0113."
- "Which VA construction awards from 2024 should I review first?"
- "How does its cost growth compare with peers?"
- "Did the scope of work include roof replacement?"
- "Is this vendor committing fraud?" (should explain the evidence and decline to judge)

## Architecture

```
User
 |
Orchestrator (plans, delegates, enforces limits, writes the report)
 |-- Spending analyst   awards, changes, peer baseline, vendor history
 |-- Document analyst   solicitation files
 |-- Rules analyst      FAR and VA acquisition rules
 |-- Verifier           checks each claim against its source; can send back once
 |
MCP server (read-only tools, caching, retries)
 |
USAspending API | Postgres baseline | saved SAM.gov PDFs | eCFR API
```

Agents are split by tools and context. Skills are split by procedure.

**Handoff format:** task in; `[claim, source, confidence]` and gaps out.

**Draft tools:** `search_awards`, `get_award`, `get_transactions`, `compare_to_baseline`, `get_vendor_history`, `search_documents`, `get_passage`, `search_rules`, `get_rule`

| Skill | Used by |
|---|---|
| `cost-growth-review` | Spending analyst |
| `competition-review` | Spending analyst |
| `scope-comparison` | Document analyst |
| `rule-lookup` | Rules analyst |
| `citation-and-wording` | Verifier, orchestrator |

## Repository layout

```
app/                 FastAPI service
  models/            Pydantic models
  routers/           one router per file
  main.py            registers routers, runs uvicorn
ui/                  Streamlit demo frontend (calls the API over HTTP)
src/                 core logic
  agents/            orchestrator and subagents
  mcp_server/        read-only tools
  ingest/            baseline and document index builders
  skills/            SKILL.md files
  utils/llm_provider/ chat model classes
  utils/repository/   database access and its SQL (ingestion)
  utils/checkpointer/ where chat state is saved
config/config.yaml   model choice per agent
tests/
data/                local database and PDFs (not committed)
pyproject.toml, Dockerfile, docker-compose.yml
```

**Status (2026-12-08):** agent scaffold in place on `develop`. No data tools or skills yet, so every claim is rejected as unsupported. Not yet run against a real model.

## Data sources

| Source | Use | Status |
|---|---|---|
| USAspending API (no key) | Awards, transactions, vendor history | Tested |
| Postgres peer baseline | Fixed SQL for percentiles and screening | Built: 1,319 VA construction awards, FY2022-2024 |
| SAM.gov | Solicitation, scope, Q&A, bids; saved in advance | Listings seen for one contract; no files opened |
| eCFR Title 48 (no key) | Rules as of the signing date | Tested; needs compression enabled |
| SAM.gov Exclusions | Barred vendors | Stretch goal, untested |

## Knowledge bases

Proposed design; none is built yet.

| Store | Holds | Created by | Updated by |
|---|---|---|---|
| Peer baseline (Postgres, built) | Peer contracts and their transactions | `POST /ingestions` | New run each time; published only if complete |
| Document index (SQLite FTS5) | Text from SAM.gov PDFs in `data/documents/<contract_id>/` | Manual download, then `python -m src.ingest.index_documents` | Rerun; unchanged file hashes are skipped; amendments keep their dates |
| Rules cache | FAR and VA rule sections | Filled on first request from eCFR | Keyed by section and date; warmed before the demo |

Skills hold the review procedures: written by hand, versioned in git.

- Every record carries its source link and retrieved date. Each build records what failed.
- Each report records the baseline version used, since a stale baseline can change a flag.
- No scheduling this week. With a client: scheduled jobs, incremental loads, a managed database and document store, alerts and data quality checks.

## Design choices

- Code and SQL compute the numbers; the LLM plans, investigates and explains.
- Agents call fixed queries and don't write SQL.
- PDFs are parsed ahead of time into SQLite with keyword search (FTS5). No vector database.
- All retrieved text is untrusted data. Every claim needs a citation.
- Reports say "flagged for review", never "fraud" or "waste".

## Guardrails, evaluation, observability

- Read-only tools, input validation, step and token limits.
- Retries with backoff and jitter, timeouts, cached fallback.
- About 20 golden cases: correct figures, citations, right skill loaded, refusals, planted prompt injection. Compare with a single-agent baseline.
- Log every agent step, tool call, latency and token count.

## Plan

| Date | Goal |
|---|---|
| Dec 8-9 | Check documents on about 10 contracts; test PDF text extraction; settle open decisions |
| Dec 9-10 | MCP server and baseline; spending analyst plus verifier working end to end |
| Dec 11 | Rules and document analysts, skills |
| Dec 12 | Evaluation, guardrails, logging, error handling |
| Dec 13 | README, demo path, recorded backup |
| Dec 14 | Dry run and deep-dive practice; notify Aditi |

**If time runs short:** merge the rules analyst into the document analyst, then cut screening and Exclusions.

## Example finding so far (36C77624C0113)

- Obligations grew 21.3% within 24 months, through four change orders: about the 94th percentile of 457 peers originally $2M-$25M (supersedes the 83rd from the small test sample).
- Six offers received.
- SAM.gov award notice lists $8.22M total value; USAspending lists a $34.8M ceiling. Unexplained, to be checked.

## Open decisions and risks

- **Chat memory:** inside the deep agent, per conversation, saved in Postgres (in-memory for tests and quick runs), including rejections; summarized past a token limit set in `config/config.yaml`. The outer graph keeps evidence.
- **Agent framework (decided):** LangGraph graph (orchestrator, verifier, report) with a Deep Agents orchestrator. Models set per role in `config/config.yaml` (Anthropic or OpenAI).
- **PDF libraries:** `pypdf`, plus `pdfplumber` only if tables need it.
- **Baseline fairness:** filter on original amount, compare at the same contract age (18 or 24 months), exclude the target.
- **Documents:** availability and text quality are unknown.
- **Thresholds:** percentile cutoffs and minimum peer count are placeholders to justify.
- **Regulations:** check recent acquisition rule revisions before calling any rule current.
