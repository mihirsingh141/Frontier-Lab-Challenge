# Decisions

| Date | Choice | Alternative | Why, and the trade-off |
|---|---|---|---|
| 2026-12-08 | VA construction contracts only | All contracts | Depth in one week; other domains need their own baseline and rules |
| 2026-12-08 | Agents split by tools and context, skills by procedure | One agent per contract type or per skill | Less duplication; less isolation between analyses |
| 2026-12-08 | Fixed SQL queries behind tools | Agent writes SQL | Repeatable and safe; only planned questions |
| 2026-12-08 | SQLite FTS5 keyword search | Vector database | Simple to explain; can miss different wording |
| 2026-12-08 | `app/` (HTTP), `src/` (logic), `ui/` (frontend) | One package | Logic is testable without HTTP; one extra layer |
| 2026-12-08 | UI calls the API over HTTP | UI imports `src/` | Same path as a real client; two processes to run |
| 2026-12-08 | uv with a committed lock file | pip and requirements.txt | Reproducible installs; one more tool |
| 2026-12-08 | Streamlit as an optional extra | One dependency list | Smaller API image; needs `--all-extras` locally |
| 2026-12-08 | LangChain and LangGraph for agents | Claude Agent SDK, own loop | A skill I list and can defend; more framework to explain |
| 2026-12-08 | Deep Agents orchestrator | Hand-built analyst graph | Less code, adapts to the question; less predictable |
| 2026-12-08 | Two-step graph: orchestrator, verifier (one retry), report | Verifier as a subagent | Verification cannot be skipped; retry adds cost |
| 2026-12-08 | Report built by code from verified claims | Model writes the report | No unchecked prose; plainer output |
| 2026-12-08 | Provider classes behind one base, registered by decorator and auto-imported, chosen in `config/config.yaml` | Hand-kept dict in a factory; `init_chat_model` | A new provider needs no list edit; registration is less visible and depends on the `*_model.py` file name |
| 2026-12-08 | Remove default file-writing, search and shell tools and the general-purpose subagent; keep `read_file` | Keep Deep Agents defaults | Least privilege; relies on a beta profile API; `read_file` only sees in-memory state files with the current backend |
| 2026-12-08 | Chat memory inside the deep agent (`checkpointer=True`), including rejected claims and why | History in the outer graph with verified answers only (tried first) | Agent learns from rejections and keeps its steps; unverified text sits in its context, so the verifier remains essential |
| 2026-12-08 | Summarize past 60k estimated tokens, keep 10 messages | Fixed message cap; library default of 85% of context | Keeps old context at bounded cost; summaries add model calls and can lose detail |
| 2026-12-08 | Postgres checkpointer; in-memory by default outside Compose | Redis checkpointer | Durable and queryable, maintained in the LangGraph repository; slower than Redis, no built-in expiry |
| 2026-12-08 | Local database password committed in `config/config.yaml` | Password in `.env` | One-step setup for a local demo; breaks the no-committed-secrets rule, so a real deployment needs a secret manager |
| 2026-12-08 | Baseline in the same Postgres, schemas `raw`, `analytics`, `meta` | SQLite file | One database to run, JSONB and percentile functions; chat state and analytics share a server |
| 2026-12-08 | ELT: store raw JSON, transform with SQL | Transform in Python before loading | Rules can change without refetching; stores more |
| 2026-12-08 | Endpoint returns 202 and runs in the background; one run at a time | Synchronous request; job queue | Simple; a restart interrupts the run (resumable) |
| 2026-12-08 | 10 threads, one shared limiter at 8 requests/second, backoff with jitter | Unlimited threads; async | Predictable load; the rate is our own choice |
| 2026-12-08 | Publish only complete runs; refuse oversized scopes | Publish partial; truncate | No silently biased baseline; one bad award blocks publishing until resumed |
| 2026-12-08 | Growth measured over 24 months from award, per dataset | Lifetime growth | Fair across ages; ignores later changes |
| 2026-12-08 | Status row per award (stage, error, attempts, worker); failed awards retried in up to 3 extra rounds with growing pauses | Per-worker status; retry forever; no automatic retry | Failures are queryable and healthy awards are never refetched; a stubborn award blocks publishing until resumed |
| 2026-12-09 | Database behind base classes (`database_backend` in config; Postgres in `postgres_repository.py`, SQL in `sql/postgres/`) | One file per concern; Postgres-only code in `db.py` | Swapping databases means one new file; ingest SQL still needs a rewrite per dialect |
| 2026-12-09 | One generic `execute_sql` tool instead of `compare_to_baseline`/`screen_awards` | Fixed analysis tools | Agent can ask any question; safety comes from the `agent_readonly` role (SELECT on `agent` views only, read-only sessions, 5s timeout, 50-row cap), not from parsing SQL |
| 2026-12-09 | MCP server runs as a stdio subprocess (`python -m src.mcp_server`); tools: `get_award`, `get_award_transactions`, `execute_sql` | Separate HTTP service | Simplest to demo; each agent session starts its own server |
| 2026-12-09 | Live lookups use a read-through cache (`cache.api_responses`, 24h TTL, stale copy served if API is down, labelled `stale`) | Always live; write into baseline | Fewer API calls; baseline stays untouched |
| 2026-12-09 | Agents get MCP tools through one long-lived stdio session (`McpToolbox`, opened in the API lifespan); only spending-analyst has them | Session per call (restarts the server every call); tools on the orchestrator | Fast calls, least privilege; the server subprocess lives and dies with the API |
| 2026-12-09 | Evidence recorded by an MCP tool interceptor into a per-run `EvidenceRecorder` (ContextVar) | Trust the model to report what it saw | The agent cannot alter what is recorded; the verifier checks claims against stored results |
| 2026-12-09 | `FigureVerifier`: every number in a claim must appear in the cited records (rounding allowed, ratio-to-percent allowed); no query re-execution | Re-run SQL; LLM judge | Tool results are deterministic, so stored copies are the truth; derived numbers must be computed in SQL. Does not check wording or numbers written as words |
| 2026-12-09 | Schema and procedure live in the `cost-growth-review` skill, not an MCP resource | MCP resource for the schema | Schema is only useful with the procedure around it; skill loads on demand from `src/skills/` through a read-only filesystem backend |
| 2026-12-09 | First real run on OpenAI `gpt-6-luna` (model exists for this key) | Anthropic | Key available now; provider is a config switch |
| 2026-12-09 | Orchestrator returns `reply` (chat text) plus `findings`; report = checked reply, then verified claims | Separate writer node after the verifier | No extra model call and no second place where numbers can change; a reply figure must appear in a verified claim's records, else the reply is dropped |
| 2026-12-09 | Rules from the eCFR API (title 48, chapters FAR=1 and VAAR=8), read as of the contract's signing date; tools `search_rules` (not citable) and `get_rule` (citable, record_id `ecfr:<section>:<date>`) | Pre-download all rules into a database; one combined search | Always current and exact for the date; no ingestion to maintain. Needs the API (cached 24h, stale fallback). Search is for discovery only so the verifier only ever sees text that was read |
| 2026-12-09 | Each analyst gets only its own tools (map in `subagents.py`); orchestrator gets the signing date from the spending analyst before delegating rule questions | One shared tool list | Least privilege; the rules analyst cannot look up awards, so dates must be handed over |
| 2026-12-09 | Rules search is hybrid: one OpenSearch index (Compose, single node) holds BM25 text and OpenAI `text-embedding-3-small` vectors; a search pipeline blends scores 0.4 keyword / 0.6 vector | Separate keyword and vector stores; eCFR's own keyword search | One system, one query; weights are placeholders to tune with the eval set. Falls back to eCFR keyword search if the index or embeddings fail |
| 2026-12-09 | Index covers all of Title 48 (FAR plus every agency supplement), current text only, one chunk per ~1,500 characters; `get_rule` still reads the exact text for the contract date | FAR+VAAR only; index every dated version | Any agency's contract can be asked about; search may miss sections removed or reworded after signing |
| 2026-12-09 | Index build fetches parts with 4 parallel workers at 2 requests/second | Sequential (about 5s per part, over an hour); 8 workers at 4/s | eCFR takes seconds per request and answers 429 when pushed harder; retries with backoff cover occasional 429s |

**Proposed, not yet confirmed:** read-through API cache kept separate from the peer baseline.
