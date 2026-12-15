# Interesting discoveries

Things I tried, what happened and what I concluded. All runs used `openai/gpt-6-luna` with the
multi-agent design, on 2026-12-13 and 14.

## Giving the model more search context did not save tool calls

**Question.** `search_rules` returned one 300-character excerpt per section. A section is split
into chunks of about 1,500 characters, so other important passages were hidden. Would showing
more let the model pick better and call `get_rule` less?

**What I tried**, on the five rule-related eval cases:

| Version | What happened |
|---|---|
| 12 best chunks in full, any section | No gain in pass rate, about 9% more tokens. One long section took 4 of the 12 places and pushed others out |
| 8 sections, up to 3 excerpts each, full chunk (1,500) | 10 `get_rule` calls |
| 8 sections, up to 3 excerpts each, 300 characters | 10 `get_rule` calls |

**What I kept.** 8 sections, up to 3 excerpts each, 300 characters. The cap per section keeps a
second important passage without letting one long section crowd out the rest. The length is a
setting, `tools.rule_excerpt_chars`.

**Why longer excerpts did not help**

- The model has to call `get_rule` anyway: only that returns the wording on the signing date,
  with an ID that can be cited. Better search results change which sections it reads more than
  whether it reads them.
- It often knows the section number and never searches. In the last comparison only one case,
  `three-analysts`, searched at both lengths: 3 searches and 6 reads each time, with about
  7,000 more tokens for full excerpts.
- Search results are sent again on every later model call, so long ones cost more than once.

**What this does not show.** One run per version and five cases, so differences in pass rate
(3/5 against 5/5) are within run-to-run variation. A better test would run each version several
times, and check which sections search returns for known questions, with no agent involved.

**One line for the interview:** "I expected more context to mean fewer tool calls. I measured
it, and the reads stayed the same, so I kept the cheaper version."

## Most rule sections are short, but a few are very long

**Question.** Are regulation sections small enough to embed and to read whole? I measured all
10,117 sections of Title 48 in the search index (2026-12-14).

| Section length (characters) | Sections | Share | What happens to them |
|---|---|---|---|
| Up to 500 | 3,934 | 38.9% | One chunk |
| 501 to 1,500 | 3,376 | 33.4% | One chunk |
| 1,501 to 3,000 | 1,518 | 15.0% | Usually split into chunks |
| 3,001 to 8,000 | 1,029 | 10.2% | Split |
| 8,001 to 32,000 | 239 | 2.4% | Split, and `get_rule` cuts them at 8,000 |
| Over 32,000 | 21 | 0.2% | Also too long to embed whole (about 8,000 tokens) |

The shortest is 16 characters, the median 721 and the longest 157,797 (DFARS 252.225-7036). In
all, 2,808 sections (28%) were split, giving 17,941 chunks.

**What I concluded**

- Chunking is needed. A few sections are over the embedding limit, and smaller pieces match a
  question better than one vector for a long clause.
- Known limit: 260 sections (2.6%) are longer than `get_rule` returns. Search can match text
  near the end that the model then cannot read. FAR 2.101 (definitions) is one of them. The fix
  would be to let `get_rule` read a long section in parts.

## The public SAM.gov API could not supply most of the documents

**Question.** A scope review needs the bid package: statement of work, specifications, drawings
and amendments. Can the app fetch these for any award through SAM.gov's public API?

**What I found** (checked by hand, December 2026)

| Shortcoming | Effect |
|---|---|
| The API appears to return only notices that are still active | Most past awards are not found, and past awards are what this app reviews. It reached only 2 of our awards |
| A search needs a posted-date window of at most one year | The window has to be worked out from each award's signing date |
| Personal keys have a small daily quota | Downloads are limited to 0.5 requests a second, and only a few awards are indexed |
| The website shows more than the API | Scripting the website raises a terms-of-service question, so I did not do it |

**What I did.** I downloaded the attachments by hand from the SAM.gov website for four
construction solicitations, 85 files in all: 36C26124R0053, 36C24222R0118, 36C77622B0026 and
36C10D23R0006. They go in `data/documents/<solicitation number>/`, and `make index-documents`
indexes them. The documents are not in the repository.

The document source is swappable. `folder` (the default) indexes what is already on disk, and
`sam_api` downloads through the official API into the same folder first.

**What I would do for a real client.** Read the contract files from the agency's own system, or
get an approved bulk feed, instead of depending on the public API.

**One line for the interview:** "The public API mostly covers open solicitations, not past
awards, so I downloaded four packages by hand and built the source to be replaceable."

## Why documents have a list tool and rules do not

**Question.** `search_documents` already returns file names, which is what
`read_document_pages` needs. Is `list_documents` worth having, and should rules have the same?

**What the traces showed** (84 traces that used the document tools)

| Page reads (524 in all) | Count |
|---|---|
| The file had appeared in an earlier search | 465 (89%) |
| The file was only seen in the list | 55 (10%) |
| Neither | 4 |

The list was called in all 84, but the document skill tells the analyst to call it first, so that
alone does not show it is needed. Search usually supplies the file name.

**Why I kept it.** A reviewer needs to know what was not checked, and only the list shows:

- files that cannot be read, such as scanned drawings, which search never returns
- everything in the package, such as how many amendments there are
- that a "no document mentions this" answer covered the documents that exist

**Why there is no list tool for rules**

| | Documents | Rules |
|---|---|---|
| Size | About 20 files per package | 10,117 sections |
| Items that cannot be read | Yes, scans and drawings | No, it is all text |
| Need to know the whole set? | Yes | No, only the sections that apply |

Listing every section would flood the context. A narrower tool, listing the sections of one
part (such as FAR 43), could help the model browse: in one run it asked `get_rule` for `43.2`,
a subpart rather than a section, got an error and carried on. I have not built it, since that was
a single slip and each extra tool is one more choice for the model.

**One line for the interview:** "Search finds passages, but only the list shows what the whole
package holds, including what cannot be read."

## Why awards ingestion can resume and rules ingestion cannot

**Awards** (about 27 minutes for 6,202 awards, at least two API calls each):

- Each award is saved in Postgres as it arrives, with a status row, so finished work survives a
  failure and `--resume` fetches only the rest.
- Publishing is all or nothing, so without resume one bad award would mean fetching all of them again.
- The status rows are needed anyway (retry rounds, publish check), so resume added very little.

**Rules** (about 30 minutes according to the README; not timed for this note):

- One command rebuilds everything. A failed build is deleted and the old index keeps serving.
- Resume would be much more work: keep the half-built indexes, record the run and which parts are
  fully written, and do that for both the keyword and the vector store.
- One part that fails to download or parse is skipped, not fatal, so the index can go live with gaps.

**Honest position:** there is no note that the two were weighed against each other when built. A
late failure in a rules build does lose the whole run.

**What I would do next:** cache embeddings by a hash of the model name and chunk text. A rerun would
still download and write everything but skip embeddings already paid for. It wraps the embedder, so
the indexer and stores do not change. How much time it saves is not measured. I would also record
each run (rules date, failed parts) and keep the old index if any part failed.
