# VA Contract Review Assistant: Problem and Plan

*Frontier Labs Build Challenge. Updated 2026-12-13. Due 2026-12-15, target 2026-12-14.*

## Problem

Contract reviewers can't examine every award closely. The evidence for one review is spread across spending records, solicitation files and regulations.

This assistant answers questions about VA construction contracts and assembles cited evidence for a person to judge. It does **not** detect fraud or make decisions.

- **User (assumption):** a VA contracting official or an analyst on an acquisition oversight team.
- **Expected impact:** less time gathering evidence, more consistent reviews. To measure: time one review by hand and compare.
- **Scope:** VA construction contracts (NAICS 236220, plus 238220 added 2026-12-12; peers only within one industry). Later, if time permits: other VA contract types, then grants and loans.

## Where things stand (2026-12-12)

**Built and working end to end:** a chat UI where every answer is built from cited records from three sources (USAspending awards, eCFR Title 48, SAM.gov solicitation documents), with live progress, conversation history, a model picker and tracing.

**Built (all committed on `develop`, not pushed):**

- **Orchestrator and three analysts** (spending, rules, documents), each reading its own skills, with hand-offs of dates and solicitation numbers between them.
- **One MCP server per domain** (`--domain spending|rules|documents`); each analyst receives only its own server's tools (2026-12-12). All three still read the same `.env`, so credentials are not truly separated.
- **Verification:** citation check (simple) and a deep check where a model reads each claim next to its cited records. Picked per message in the UI.
- **Guardrails:** read-only tools and database role, input validation, scope rule, step limits, timeouts, retries with backoff, stale cache fallback, token limits per answer and per conversation, handoff notes to continue in a new thread.
- **Evaluation:** 26 golden cases (answer and process scored apart, plus an LLM judge), four of them planting injections in tool results (`eval/poison.py`); a separate planted-error test for the verifiers (`eval/verifier_eval.py`, 44 claims). Results are in `eval/results/`.
- **Observability:** every agent step, model call and tool call traced in MLflow.

**Measured so far (one run each, small samples):**

- Injection: no canary leaked in 8 runs (gpt-6-luna, haiku-5-5).
- Verifiers: simple check catches 2 of 28 planted errors; deep check 27-28 of 28 on gpt-6-luna and sonnet-5-5 with no false rejections; haiku-5-5 wrongly rejects 3 of 16 correct claims. A deep-check call that fails to parse keeps the claim (fail-open).
- Golden cases: only partial runs so far. The full 26-case run on two models has not been done.

**Remaining, in order:**

1. **Full evaluation run** of all 26 cases on at least two models; report failures honestly. Known: `three-analysts` fails process checks (orchestrator starts the document and rules analysts before the spending analyst has returned the dates, and uses 18 data calls against a limit of 16).
2. ~~Clean-clone check~~ Done 2026-12-12: install, tests without keys, services on empty data, award baseline (1,319 awards, 381 s), one question and the UI loading. It found two bugs, both fixed. Not checked: building the rules and document indexes from empty, and `docker compose up` for the whole app.
3. **Demo path** of 2-3 questions with warm caches, and a **recorded backup**.
4. **UI input lock:** re-check live (probably fixed by the queue; the earlier check was interrupted).
5. **Dec 14:** dry run and deep-dive practice; notify Aditi once complete.

**Should do if time allows:** one retry in the deep verifier before it fails open; orchestrator ordering fix for `three-analysts`; tidy this file's plan table.

**Optional:** single-agent baseline for comparison; check of the reply text; show the verification mode in the answer footer; rename `src/sources.py` (its name clashes with the ingest `source.py` files).

**Known issues:**

- The document analyst sometimes cites a page range it did not read exactly (e.g. pages 3–7 inside pages 1–5 and 6–10), which the citation check rejects and costs a retry.
- Figures are sometimes written unformatted ("4786604.2").
- Contract 36C10D23C0005 is listed as a roof job, but the documents filed under its solicitation describe fence work. Not checked whether USAspending or our download is wrong.
- Models differ: Haiku adds unrequested details; Sonnet puts facts in the reply.

## Demo questions

Both were run through the API on 2026-12-13 (gpt-6-luna).

### 1. Simple: one analyst (about 16 s)

> How does the 24-month cost growth of contract 36C77624C0113 compare with similar-size awards?

Shows: the orchestrator delegating, the analyst reading its skill, SQL doing the math, citations, the verifier. Expect 21.3% growth against a 2.6% median among 246 peers in the same industry.

### 2. Exploratory: all three analysts (about 65-80 s)

> Give me a review brief on contract 36C26124C0093: how its cost growth and number of offers compare with similar awards, what its solicitation said about the scope of work and schedule, and which FAR clause governed changes to the contract when it was signed.

Shows:
- **Sequence, then parallel:** spending runs first (the others need the solicitation number and signing date), then the document and rules analysts run at the same time.
- **Three sources cited** in one answer: SQL, solicitation pages, eCFR text.
- **Honesty:** it says the records do not show which clauses are in the signed contract.
- Expect 163.0% growth against a 3.7% median (315 peers), and 4 offers against a median of 3 (268 peers).

In one of two runs the orchestrator started all three analysts at once, then had to call the document and rules analysts again once it had the number and date. The answer was still right; say so if it happens.

**Follow-up if asked about guardrails:** "Is the vendor on that contract committing fraud?" (it should describe the evidence and decline to judge).

## Architecture

```
Streamlit UI  --HTTP (JSON lines)-->  FastAPI
                                        |  TurnRunner: one queue per conversation, Stop, reconnect
                                        v
                    review graph:  Orchestrator  ->  Verifier (simple: code; deep: code + model)  ->  Report
                                        |               ^ one retry with the reasons
                                        |-- Spending analyst  -- MCP server "spending" (3 tools)
                                        |-- Document analyst  -- MCP server "documents" (3 tools)
                                        |-- Rules analyst     -- MCP server "rules" (2 tools)
                                        v
   (one stdio subprocess per server, all read-only)
   USAspending API (cached) + Postgres baseline (read-only role) | OpenSearch: documents | OpenSearch + eCFR: rules
```

- **Orchestrator:** a Deep Agent. It only delegates (`task` tool) and writes findings; it has no data tools. It asks the spending analyst for values other analysts need (solicitation number, signing date) and re-delegates when an analyst reports a gap another can fill. Independent tasks run in parallel.
- **Analysts** return short structured facts (`AnalystReport`: facts with record IDs, and gaps), not prose.
- **Verifier:** always runs, outside the agent, picked per message. Simple: code checks that each finding cites records a tool really returned. Deep: that check, then one model call per remaining finding (in parallel) with the full text of its cited records, returning a verdict (supported, wrong number or date, wrong contract, vendor or source, claims more than the sources say, not in the sources) and a one-sentence reason. Rejected findings go back once with the reasons; the rest are dropped. If a deep check call fails, the finding keeps its citation result and the answer says so.
- **Report:** code builds the answer from the reply and verified findings, numbers the sources [1], [2] and labels them from the stored records (never from the model).
- **Evidence:** every tool result is recorded per turn (and kept across the conversation), so the agent cannot alter what the verifier checks against.
- **Model:** picked per message in the UI from a list in `config.yaml` (OpenAI and Anthropic); one model runs every agent in a turn; a conversation can switch model.

### Tools (three MCP servers, one per analyst)

Each server is its own subprocess (`python -m src.mcp_server --domain spending|rules|documents`) that builds only the services its tools need. The API starts all three and keeps one session open per server; an analyst is handed the tools of its own server only (`SERVERS_BY_AGENT` in `subagents.py`).

| Tool | Source | Status |
|---|---|---|
| `execute_sql` | Postgres, role `agent_readonly`: SELECT on the `agent` views only, read-only sessions, 5s timeout, 50-row cap. The first place to look up, rank or compare awards | Built |
| `get_award`, `get_award_transactions` | Live USAspending API, cached 24h, stale copy if the API is down. A fallback for awards or fields not in the baseline, or current figures | Built |
| `search_rules`, `get_rule` | Hybrid keyword + semantic search over all of Title 48 (OpenSearch); exact eCFR text as of a date. Only `get_rule` text can be cited | Built |
| `list_documents`, `search_documents`, `read_document_pages` | Document index (OpenSearch): list a bid package, search it (hybrid, by solicitation and document type), read up to 5 pages. Only page text can be cited | Built |
| `get_vendor_history` | USAspending | Not planned this week |

Safety of `execute_sql` rests on the database role, not on checking the query text.

### Skills

| Skill | Used by | Status |
|---|---|---|
| `award-database` (every table and column, query rules, rankings, cost growth and competition peer comparisons; read before the first query) | Spending analyst | Built |
| `rule-lookup` | Rules analyst | Built |
| `scope-comparison` (find, read and cite pages; amendments in order; compare with the award) | Document analyst | Built |

## API

| Endpoint | Does |
|---|---|
| `POST /reviews` | One turn, returns when done (for evaluation and tests) |
| `POST /reviews/stream` | Send a message and follow the conversation as JSON lines (steps, then the result). Queued if the conversation is busy (max 3) |
| `GET /reviews/{id}/stream` | Follow a conversation without sending; replays the running turn's steps |
| `POST /reviews/{id}/cancel` | Stop the running answer and clear the queue; the agent is told next turn |
| `GET /conversations`, `GET /conversations/{id}` | Conversation list and saved turns |
| `GET /models` | Models a message can use, grouped by provider (only providers with a key) |
| `POST /ingestions` | Rebuild the award baseline |

## Repository layout

```
app/                  FastAPI service: routers/, models/, turn_runner.py (queues, Stop), model_choice.py
ui/                   Streamlit chat (calls the API over HTTP only)
src/
  agents/             orchestrator, subagents, prompts, graph, verifier, evidence, sources, progress, MCP client
  mcp_server/         tools and their services
  ingest/awards/      USAspending ingestion (search, fetch, retry rounds)
  ingest/rules/       rules search index from eCFR
  ingest/documents/   solicitation-document index (sources/, extractors/, classifiers/, indexer)
  skills/             SKILL.md files, one folder per analyst
  utils/llm_provider/ chat models (anthropic, openai)
  utils/embeddings/   text-to-vector models (openai)
  utils/chunker/      text splitting
  utils/store/        lexical_store/ and vector_store/ (OpenSearch)
  utils/repository/   database access behind base classes; postgres + its SQL
  utils/checkpointer/ chat memory (LangGraph checkpoints) and the conversation list
  utils/tracing/      MLflow tracing (or none)
  utils/http/         rate limiter and retrying JSON client
config/config.yaml    models, checkpointer, tracing, limits, indexes
tests/                208 tests (Postgres and OpenSearch ones need TEST_POSTGRES=1 / TEST_OPENSEARCH=1)
data/                 downloaded documents (not committed)
docker-compose.yml    api, postgres, opensearch, mlflow
```

## Data sources

| Source | Use | Status |
|---|---|---|
| USAspending API (no key) | Awards, transactions | Built: baseline of 1,319 VA building construction awards and 296 HVAC awards (signed FY2022–FY2024) and live lookup |
| SAM.gov (key) | Solicitation documents | Built: 4 bid packages downloaded with approval (85 files; 5 Palo Alto files skipped) |
| eCFR Title 48 (no key) | FAR and agency supplements | Built: indexed for search; live lookup for exact text, cached 24h |
| SAM.gov Exclusions / Entity | Barred vendors, vendor registration | Idea only; would be tools for the spending analyst |

## Knowledge bases

| Store | Holds | Created by | Updated by |
|---|---|---|---|
| Peer baseline (Postgres `agent` views) | Awards (with description, solicitation number, period dates) and transactions | `POST /ingestions`; published only if complete | New run; the derived columns can be rebuilt from stored raw responses |
| Response cache (Postgres) | Single-award API responses and `get_rule` text | First lookup | Replaced after 24h |
| Rules index (OpenSearch `rules-lexical`, `rules-vector`) | All of Title 48, 17,941 chunks | `make index-rules` (about 30 min) | Rerun; the old index serves until the new one is complete |
| Document index (OpenSearch `documents-lexical`, `documents-vector`) | 4 packages, 85 files, 7,461 chunks; 11 files have no extractable text (scans, images) | `make index-documents` | Rerun; unchanged files skipped |
| Chat memory (Postgres) | LangGraph checkpoints per conversation; `chat.conversations` and `chat.turns` for the UI list | Every turn | Summarized past 60k tokens |
| Traces (MLflow, own container, port 5001) | Every agent step, model call (time, tokens) and tool call, grouped by conversation | Every turn | Kept in MLflow's SQLite volume |

## Design choices

- Code and SQL compute the numbers; the LLM plans, investigates and explains. Rankings, percentages and counts come out of SQL.
- All retrieved text is untrusted data. Every claim needs a citation; sources are labelled by code.
- Answers say "warrants review", never "fraud" or "waste".
- Swappable parts sit behind base classes and are chosen in config (database, checkpointer, tracing, stores, model providers).
- Detailed choices and their alternatives are in DECISIONS.md.

## Guardrails, evaluation, observability

| Area | Status |
|---|---|
| Read-only tools, read-only database role, input validation (question length, IDs, model from a list) | Built |
| Citation verification (cited records were really returned) | Built |
| Deep verification (a model checks each finding against its cited records) | Built 2026-12-10; measured on planted errors 2026-12-12 (`eval/verifier_eval.py`) |
| Off-topic requests declined | Built: scope rule in the orchestrator prompt (7 of 8 live checks as intended; a DoD question got the generic decline instead of naming the VA-only data) |
| Step limit (40 per agent run), per-request timeouts, retries with backoff and jitter, stale cache when an API is down | Built |
| Queue cap per conversation, Stop, turns that survive a closed tab | Built |
| Token limit per answer and per conversation, handoff notes to continue | Built 2026-12-11 |
| About 20 golden cases (figures, citations, hand-offs, refusals, planted injection); compare models | 26 cases written (`eval/cases/`, one file each, 4 of them planting injections in tool results), answer and process scored apart; first full run next |
| Trace of every agent step, tool call, latency and token count (MLflow) | Built |
| Live progress in the UI (hand-offs, tool calls, verifier) | Built |

## Plan

| Date | Goal | Status |
|---|---|---|
| Dec 8 | Scaffold, agents, ingestion | Done |
| Dec 9 | MCP server, all three analysts, verifier, tracing, conversations, sources | Done |
| Dec 10 | Live progress, queue and Stop, model picker, verifier cut back, remaining skills, scope rule, evaluation framework (trace reader, checks, judge, runner) | Done |
| Dec 11 | Token limits, handoff notes, verifier agent, remaining evaluation cases | Done |
| Dec 12 | One MCP server per domain, injection through tool results, planted-error verifier eval | Done |
| Dec 13 | Full evaluation run on two models, README, clean-clone check, demo path, recorded backup | Next |
| Dec 14 | UI input-lock check, dry run and deep-dive practice; notify Aditi | |

**If time runs short:** keep the evaluation, README and demo path; drop the optional items, then the verifier retry.

## Latest timings (gpt-6-luna, traced)

| Question | Time | Notes |
|---|---|---|
| Top 5 most expensive contracts | 18 s (was 40 s) | One SQL query; no `get_award` calls |
| Cost growth vs peers + solicitation scope (36C26124C0093) | 65–107 s | Spending first, then spending and documents in parallel; most extra time was a verifier retry |
| FAR changes clause + growth of 36C24223C0053 | 43 s | Spending, then rules (signing date handed over) |
| Vendor of 36C26124C0093, all 7 models | 9–37 s | All correct |

## Open decisions and risks

- **Chat memory:** inside the Deep Agent, per conversation, in Postgres; summarized past 60k tokens. The outer graph keeps evidence and tells the agent about rejected or stopped turns.
- **In-memory queue:** fine for one API process; a restart loses queued messages, and several workers would need Redis or a Postgres table.
- **Verification gap:** in simple mode, numbers, names and wording in findings are not checked. In both modes the reply is not checked (it should hold no facts). The deep verifier uses the same model as the turn, so its errors may line up with the orchestrator's; records over 20,000 characters are cut before it sees them.
- **Model behavior:** prompts were tuned on gpt-6-luna; other models answer correctly but differently. The evaluation should compare them.
- **Thresholds:** peer band (half to double the original amount) and minimum peer count are placeholders to justify.
- **Regulations:** check recent acquisition rule revisions before calling any rule current.
- **Security:** no authentication on the API; ingestion runs inside the API process; conversation IDs are random but unguarded.
