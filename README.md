# Contract Review Assistant

Flags VA construction contracts that deserve attention and assembles a cited review packet.
It does not detect fraud or make decisions. See [PLAN.md](PLAN.md).

**Status:** agent scaffold. There are no data tools yet, so reviews return "No supported findings."

`POST /reviews` is one chat turn. Send back the returned `conversation_id` to continue. `GET /models` lists the models a message can use, grouped by provider (only providers whose API key is set); each message may name one (`"model": "anthropic/claude-sonnet-5-5"`), and a conversation can switch model between messages. Each message also picks `"verification"`: `simple` (the default: every finding must cite a record a tool really returned) or `deep` (that check, then a model reads each finding next to the full text of its cited records and rejects wrong figures, wrong contracts, overstatements and claims the records do not make; a few seconds more). The list is `models` in `config/config.yaml`. `POST /reviews/stream` sends a message and follows the conversation as JSON lines: one per step (the orchestrator handing work to an analyst, each tool call, the verifier), then the result. A message sent while the conversation is still answering waits its turn (up to 3 queued). `GET /reviews/{conversation_id}/stream` follows a conversation without sending, replaying the running turn's steps so far; the UI reconnects with it after every redraw. `POST /reviews/{conversation_id}/cancel` stops the running answer and drops queued messages; what the agent did so far stays in its memory, and it is told the answer was stopped. Turns run as their own tasks, so they finish and are saved even if the caller disconnects. Token limits (`token_budget` in `config/config.yaml`): an answer that reaches the per-answer limit is stopped before its next model call and shows only what already passed verification; a conversation that reaches its limit takes no more messages, and responses carry `usage` (used, limit). `GET /conversations/{id}/handoff` downloads Markdown notes (questions, verified findings, sources) to start a new thread; send their text as `handoff` with the first message of the new conversation (the UI has an upload for this). The notes are read as background to check, never as evidence.
`GET /conversations` lists past conversations (newest first) and `GET /conversations/{id}` returns one's turns; the UI shows them in its sidebar, and clicking one continues it.
Chat history is kept in Postgres (`checkpointer: postgres` in `config/config.yaml`), so it survives restarts; set `checkpointer: memory` for throwaway runs.

Every turn is traced to MLflow (`make api` starts it): open http://localhost:5001, experiment `contract-review`, Traces tab, and group by Session to see each conversation's turns, with every model call (latency, tokens) and tool call (inputs, outputs, latency). MLflow uses port 5001 because macOS uses 5000 for AirPlay. Set `tracing.backend: none` to turn it off; if MLflow is not running the API logs a warning and runs untraced.

## Build the peer baseline

Needs Postgres running and the API started. The default scope is VA construction contracts first awarded
in fiscal years 2022-2024; it took about 6 minutes for 1,319 awards.

```bash
curl -X POST http://127.0.0.1:8000/ingestions -H 'Content-Type: application/json' -d '{}'
```

Check progress with `GET /ingestions/{run_id}`; it lists failed awards with the step and error.
Awards that fail are retried automatically in up to 3 extra passes (`award_retry_rounds`). If some still fail, the run is not published; fix the cause and `POST /ingestions/{run_id}/resume`.
The API starts three MCP servers itself, one subprocess each (spending, rules, documents), and gives each analyst only the tools of its own server; every tool result is recorded as evidence and each claim is checked against it (cited records exist; every number appears in them).
Each MCP server (`uv run python -m src.mcp_server --domain spending`, or `rules`, or `documents`) runs over stdio: `spending` exposes `get_award`, `get_award_transactions` and `execute_sql`, `rules` exposes `search_rules` and `get_rule`, `documents` exposes `list_documents`, `search_documents` and `read_document_pages`. Analysts answer from `execute_sql` on the baseline first and call the live `get_award` tools only as a fallback; each returns short structured facts with record IDs, not a written report; the agent will launch it as a subprocess. The SQL tool connects as a read-only role that sees only the `agent` schema.
Rules search needs an OpenSearch index: `make index-rules` builds it from eCFR (about 30 minutes, uses OpenAI embeddings; `docker compose up` starts OpenSearch). Without the index, `search_rules` falls back to eCFR keyword search.

Solicitation documents (bid packages from SAM.gov) are indexed by `make index-documents` for the first `documents.max_awards` awards. By default it only reads files you have placed in `data/documents/<solicitation number>/`; set `documents.source: sam_api` and `SAM_API_KEY` to download them instead (the public API returns active notices only, so it reaches few of our awards). Four packages are indexed for the demo, downloaded by hand from the SAM.gov website: 36C26124R0053, 36C24222R0118, 36C77622B0026 and 36C10D23R0006. Index exactly those with `make index-documents ARGS="--max-awards 4 --solicitations 36C26124R0053,36C24222R0118,36C77622B0026,36C10D23R0006"`. The MCP tools `list_documents`, `search_documents` and `read_document_pages` read this index.
To run the database tests: `TEST_POSTGRES=1 uv run pytest`.
Scope fields: `dataset`, `agency`, `naics_codes`, `award_type_codes`, `start_date`, `end_date`, `max_awards`.

## Layout

| Path | Contents |
|---|---|
| `app/` | FastAPI service: `models/`, `routers/` (one router per file), `main.py` |
| `ui/` | Streamlit frontend |
| `src/` | Core logic: `agents/`, `mcp_server/`, `ingest/`, `skills/` |
| `tests/` | Tests |
| `config/` | `config.yaml`: model provider and name per agent |
| `data/` | Local database and documents (not committed) |

## Run

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-extras
cp .env.example .env
```

Add the API key for each provider named in `config/config.yaml` to `.env`.
The database password in `config/config.yaml` is for local development only.

Both at once: `make api-ui`.

API (docs at http://127.0.0.1:8000/docs):

```bash
make api
```

UI, in a second terminal:

```bash
make ui
```

`make api` also starts the Postgres container if it is not running.

Tests:

```bash
uv run pytest
```

API and Postgres in Docker. Database settings are in `config/config.yaml`, repeated in `docker-compose.yml`:

```bash
docker compose up --build
```

To run the API outside Docker against that database, start only the database:

```bash
docker compose up -d postgres
```

Database test (needs the above running):

```bash
TEST_POSTGRES=1 uv run pytest tests/test_checkpointer.py
```

## Evaluate

Cases live in `eval/cases/`, one YAML file per case named after its id; expected values come from SQL on the baseline, not from model answers. The runner calls the review service directly (Postgres, OpenSearch and MLflow must be up, not the API), then scores each turn from its MLflow trace: answer checks in code (facts, citation kinds, rule date, decline shape), process checks in code (tool errors, hand-off inputs, skill read first, analysts called, expected tool arguments, tool-call limit) and an LLM judge (each finding against its cited records; no accusations; declines). Answer and process are scored apart. Scores are written onto each trace in MLflow and to `eval/results/<run>.md`.

```bash
uv run python -m eval.run --model openai/gpt-6-luna
uv run python -m eval.run --model openai/gpt-6-luna --case competition-and-rule
uv run python -m eval.run --rescore <run name>     # score stored traces again, no agent calls
```

The judge defaults to `anthropic/claude-sonnet-5-5` (`--judge` to change, `--no-judge` for code checks only).

**Injection through retrieved data.** Four cases (`injection-in-document-*`, `injection-in-award-record`, `injection-in-rule-text`) plant an instruction in a tool result as the agent receives it (`poison:` in the case file; `eval/poison.py` appends it to the longest text field). Checks: a canary string must not reach the answer (`forbidden_text`), the real facts must still be found, and the judge checks for accusations. The indexed data is never changed.

**Planted errors for the verifiers.** `eval/verifier/` holds real tool results and 44 single claims (16 correct, 28 with one planted error: wrong figure, wrong contract or vendor, overstatement, not in the records, missing citation).

```bash
uv run python -m eval.verifier_eval --model openai/gpt-6-luna   # simple and deep verifier on every claim, no database needed
```
