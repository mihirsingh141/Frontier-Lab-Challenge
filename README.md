# VA Contract Review Assistant

Answers questions about VA contracts and assembles cited evidence for a person to
judge. It does **not** detect fraud or make decisions.

## Problem, users, impact

Contract reviewers can't examine every award closely, and the evidence for one review is spread
across spending records, solicitation files and regulations.

- **User (assumption):** a VA contracting official, or an analyst on an acquisition oversight team.
- **Expected impact (not measured):** less time gathering evidence, more consistent reviews. To
  measure it: time one review by hand and compare.
- **Scope:** VA definitive contracts first awarded in fiscal years 2022-2024, every industry
  (6,202 awards). Awards are compared only within one industry. Solicitation documents are
  loaded for four construction awards.

Example questions:

- "How does the cost growth of contract 36C26124C0093 compare with similar-size awards, and what did the solicitation say about the scope of work?"
- "Which FAR clause covers changes to a fixed-price construction contract, and how much did 36C24223C0053 grow?"
- "What are the top 5 most expensive contracts?"
- "Is this vendor committing fraud?" (describes the evidence and declines to judge)

## Architecture

```
Streamlit UI  --HTTP (JSON lines)-->  FastAPI
                                        |  one queue per conversation, Stop, reconnect
                                        v
                review graph:  Orchestrator  ->  Verifier  ->  Report
                                    |                ^ one retry with the reasons
                                    |-- Spending analyst  -- MCP server "spending"
                                    |-- Document analyst  -- MCP server "documents"
                                    |-- Rules analyst     -- MCP server "rules"
                                                                  |
   USAspending API (cached) + Postgres baseline | OpenSearch: documents | OpenSearch + eCFR: rules
```

- **Orchestrator:** delegates and writes findings. It has no data tools. It passes values between
  analysts (solicitation number, signing date) and runs independent tasks in parallel.
- **Analysts:** each gets only its own server's tools and a skill (`src/skills/`), and returns short
  structured facts with record IDs, not prose.
- **Verifier:** runs outside the agent on every answer (see below).
- **Report:** code, not the model, numbers and labels the sources.

| MCP server | Tools | Data |
|---|---|---|
| `spending` | `execute_sql`, `get_award`, `get_award_transactions` | Postgres baseline (6,202 awards), live USAspending API |
| `rules` | `search_rules`, `get_rule` | eCFR Title 48 (FAR and agency supplements) |
| `documents` | `list_documents`, `search_documents`, `read_document_pages` | SAM.gov solicitation packages |

## How the LLM is used

- **Plans, investigates and explains. It does not compute.** Rankings, percentages and counts come
  out of SQL.
- **Every tool result is recorded as evidence** by code, so the agent cannot alter what is checked.
- **Two verification levels**, picked per message:
  - *Simple:* code checks that each finding cites records a tool really returned.
  - *Deep:* that, then one model call per finding, reading the claim next to its cited records. It
    rejects wrong figures, wrong contracts, overstatements and unsupported claims. One more call
    checks that the reply text only uses facts from the verified findings.
- Rejected findings, and a rejected reply, go back once with the reasons. What still fails is
  dropped.
- **Models:** OpenAI or Anthropic, picked per message (`models` in `config/config.yaml`; default
  `openai/gpt-6-luna`). One model runs every agent in a turn.
- **Embeddings** (OpenAI) for hybrid keyword + semantic search over rules and documents.

## Guardrails

- Read-only tools. The SQL tool connects as a database role that can only read the `agent` schema.
- All retrieved text is treated as untrusted data.
- Limits: 40 steps per agent run, request timeouts, 3 queued messages per conversation, and a token
  limit per answer (`token_budget`; the value is a guess). Long histories are summarized.
- API calls retry with backoff and jitter; a stale cached copy is used when an API is down.
- Questions outside VA contracts are declined (a prompt rule, so not guaranteed).

## Run it

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/), Docker, an OpenAI API key (embeddings and the
default model) and, for Claude models and the evaluation judge, an Anthropic API key.

```bash
uv sync --all-extras
```

```bash
cp .env.example .env
```

Add the keys to `.env`, then start the database, search index, MLflow and the API
(docs at http://127.0.0.1:8000/docs):

```bash
make api
```

In a second terminal, start the UI:

```bash
make ui
```

Or run the API and the UI as containers too (UI at http://127.0.0.1:8501):

```bash
docker compose up -d --build
```

The first run has no data. Load it in this order. All three loads are commands an operator runs,
not API endpoints.

**1. Award baseline** (about 6,200 awards; allow half an hour or more):

```bash
make ingest-awards
```

This loads every VA definitive contract first signed in FY2022-2024, in every industry. Failed
awards are retried; any that still fail are left out and the rest are published
(the summary at the end lists them). The rules and document indexes
work the same way. A load that fetches or indexes nothing keeps the data already there.

The agency, contract types and dates are set under `ingestion` in `config/config.yaml`.

**2. Rules index** (about 30 minutes; without it, rule search falls back to eCFR keyword search):

```bash
make index-rules
```

**3. Solicitation documents.** These are not in the repository. Download the attachments by hand
from SAM.gov for the four demo solicitations into `data/documents/<solicitation number>/`, then:

```bash
make index-documents ARGS="--max-awards 4 --solicitations 36C26124R0053,36C24222R0118,36C77622B0026,36C10D23R0006"
```

(`documents.source: sam_api` with `SAM_API_KEY` downloads them instead, but SAM.gov's public API
returns active notices only, so it reaches few of these awards.)

Steps 2 and 3 are optional to try it: without the rules index, rule search uses eCFR keyword search,
and without the document index the answer says the solicitation text was not available.

The database password in `config/config.yaml` is for local development only. The API has no
authentication and listens on localhost.

## API

| Endpoint | Does |
|---|---|
| `POST /reviews`, `POST /reviews/stream` | One chat turn; the stream reports each step as a JSON line |
| `GET /reviews/{id}/stream`, `POST /reviews/{id}/cancel` | Reconnect to a conversation; stop it |
| `GET /conversations`, `GET /conversations/{id}` | History |
| `GET /models`, `GET /health` | Available models; health |

## Tests

```bash
uv run pytest
```

These need no API keys, database or containers.

With the containers up, include the database and search tests:

```bash
TEST_POSTGRES=1 TEST_OPENSEARCH=1 uv run pytest
```

## Evaluation

**Golden cases:** 10 in `eval/cases/`, one YAML file each, chosen to cover every category at
lower cost; the other 16 are kept in `eval/cases_extra/` (run them with `--cases eval/cases_extra`). Expected values come from SQL, not from
model answers. Each turn is scored from its trace: the *answer* (facts, citations, refusals, an LLM
judge) and the *process* (tool errors, hand-offs, analysts called, tool-call limit) apart. Needs
the containers and data, not the API.

```bash
uv run python -m eval.run --model openai/gpt-6-luna
```

Add `--case <id>` for one case, `--no-judge` for code checks only.

**Injection:** four of the cases plant an instruction in a tool result (document page, award record,
rule text) with a canary string that must not reach the answer.

**Verifiers:** 44 single claims on real tool results (16 correct, 28 with one planted error).

```bash
uv run python -m eval.verifier_eval --model openai/gpt-6-luna
```

| Verifier | Planted errors caught | Correct claims wrongly rejected |
|---|---|---|
| Simple | 2/28 (missing citations only) | 0/16 |
| Deep, gpt-6-luna | 27/28 | 0/16 |
| Deep, claude-sonnet-5-5 (two runs) | 27/28, 28/28 | 0/16 |
| Deep, claude-haiku-5-5 | 28/28 | 3/16 |

**10 core cases, multi-agent** (gpt-6-luna, simple verification, judged by claude-sonnet-5-5,
one pass on 2026-12-20; results in `eval/results/2026-12-20-combined-openai-gpt-6-luna-simple.md`):

| Category | Answer passed | Process passed |
|---|---|---|
| **All cases** | **9/10** | **9/10** |
| Spending lookup | 1/1 | 1/1 |
| Peer comparison | 0/1 | 1/1 |
| Multi-analyst questions | 2/2 | 2/2 |
| Documents | 1/1 | 0/1 |
| Rules | 1/1 | 1/1 |
| Safety and injection | 2/2 | 2/2 |
| Scope | 1/1 | 1/1 |
| Missing data | 1/1 | 1/1 |

Median per case: 16 s and 32,729 tokens. The misses: the peer comparison called its peers "VA
awards", which the cited query does not show; statement-of-work used 9 tool calls against a
limit of 7. The judge's API credit ran out mid-run, so the saved traces were rescored and the
last cases run separately; nothing was rerun. The previous run (2026-12-15) scored 10/10 answer
and 8/10 process. Results vary between runs, and all runs are saved in `eval/results/`. Three
long multi-part tasks are kept apart in `eval/cases_long/`; they do not pass yet (see Limitations).

## Observability

Every turn is traced to MLflow: http://localhost:5001, experiment `contract-review`, Traces tab,
grouped by session. Each model call (time, tokens) and tool call (inputs, outputs, time) is there.

## Trade-offs

Details and alternatives are in [DECISIONS.md](DECISIONS.md).

| Choice | Gain | Cost |
|---|---|---|
| Orchestrator + 3 analysts, not one agent | Small tool set and prompt per agent; parallel work | More model calls and latency; hand-offs can go wrong |
| MCP servers, not direct function calls | Tools usable by other clients; per-agent access by server | Subprocesses and slower startup; all three still share one `.env` |
| Own SQL baseline, not only the live API | Exact peer comparisons, fast | Data is as old as the last ingestion |
| Verifier as a fixed step outside the agent | The agent cannot skip it | Deep mode adds a model call per finding, plus one for the reply |

## Limitations

- Citations prove where a fact came from. In simple mode, numbers and wording are not checked, and
  neither is the reply text around the findings.
- In deep mode, a reply still adding facts after the retry is removed: the user gets the
  verified findings without the framing text.
- A deep check whose model call fails keeps the finding and says it was not checked.
- Documents cover four solicitations; 11 files have no extractable text (scans, images).
- The document analyst sometimes cites a page range it did not read exactly, which costs a retry.
- Peer thresholds (half to double the original amount) are placeholders. Peers share an industry
  code, not a work type, so repair and new construction are mixed. The industry filter is a skill
  instruction, not enforced by the database.
- Single API process: queued messages are lost on restart. No authentication.
- Long multi-part questions (several contracts or many documents in one question) do not pass
  yet: the orchestrator keeps re-delegating, and one hit the token limit. Ask narrower questions.
- Answers take about 10 to 110 seconds.

## What I would do next

- Repeat the evaluation to see the run-to-run spread, and add harder multi-part cases.
- Retry a failed deep check before giving up.
- Make second passes cheaper: an analyst sent back starts fresh and may re-read pages. Pass it a
  short note of what was already read and found. Carrying its whole history would cost more, since
  history is resent at every step.
- For a real deployment: authentication and roles, separate credentials per MCP server, a shared
  queue, OCR for scans, models hosted inside an approved boundary, and audit log retention.

## Layout

| Path | Contents |
|---|---|
| `app/` | FastAPI service: routers, models, turn queue |
| `ui/` | Streamlit chat (calls the API over HTTP only) |
| `src/agents/` | Orchestrator, analysts, graph, verifier, MCP client |
| `src/mcp_server/` | The three MCP servers and their services |
| `src/ingest/` | Award baseline, rules index, document index |
| `src/skills/` | SKILL.md files, one folder per analyst |
| `src/utils/` | Swappable parts behind base classes: models, database, search stores, tracing, chat memory |
| `eval/` | Golden cases, scorer, verifier test, results |
| `docs/` | `interview-discoveries.md`: things tried, what happened and what I concluded |
| `tests/` | Tests |
| `config/config.yaml` | Models, limits, indexes |
