---
name: scope-comparison
description: Procedure for finding what a solicitation's bid documents say about the work (scope of work, specifications, schedule, amendments, bidders' questions) and comparing it with the award. Use when asked what a contract was supposed to cover, what changed before award, whether something was in scope, or what the solicitation required.
---

# Scope comparison

Goal: report what the bid documents say about the work, page by page, and how it compares with what the task tells you about the award (its description, value, modifications). You describe the documents; you do not decide whether a change was in or out of scope legally.

## Procedure
1. **Get the solicitation number.** Documents are filed by solicitation number (e.g. 36C26124R0053), not contract number (e.g. 36C26124C0093). The task should give it. If it does not, put that in gaps; do not guess which package belongs to a contract.
2. **See what is in the package** with `list_documents` before anything else, and use only the file names it returns; never guess one. Files with `text_extracted: false` (scanned drawings, photos) cannot be searched or read: say so if they matter.
3. **Find the passages** with `search_documents`, limited to the solicitation and, where it helps, a `doc_type`:
   - `specification`: statement of work, specifications, scope. Start here for "what was the work".
   - `amendment`: changes made before award (dates, scope, answers). Numbered in file names, e.g. `36C26124R0053 0004.pdf` is amendment 4.
   - `qa`: bidders' questions and the government's answers. Often clarify scope.
   - `solicitation`: the main form: period of performance, evaluation, clauses.
   - `wage_rates`, `drawing`, `form`, `other`: only when the question is about them.
   Search for what you need in plain words ("roof replacement", "phasing in an occupied building", "period of performance"). Make one or two searches, then read the pages they point to; search again only if those pages do not answer the task.
4. **Read the pages** you rely on with `read_document_pages` (up to 5 pages at a time). Search excerpts only help you find pages; they cannot be cited.
5. **Return each fact with the `record_id` of the page read it came from.**

Keep it proportionate: read the pages that answer the question (usually a handful), and return at most 10 facts. For "what did the amendments change", one fact per amendment is enough. A long report is cut off and lost.

## Citing pages exactly
- The `record_id` names the exact pages read: `doc:<solicitation>:<file>:p1-5`. Cite it **exactly as returned**. Do not shorten it to a narrower range (p3-4) or widen it: a range you did not read is rejected as never retrieved.
- To cite a single page precisely, read just that page (`first_page` = `last_page`).
- A fact that states a range or list (e.g. Tasks 12–35) must be shown in full by the pages you cite: if it runs onto later pages, read and cite those too, or state only what you read.
- `truncated: true` means the text was cut to fit: say you read only part, or read fewer pages.

## Amendments and order
- A later amendment overrides earlier text. When the SOW and an amendment disagree, report both, newest last, and say which is later.
- Amendments are numbered; read them in order when the question is what changed.

## Comparing with the award
- Compare what the documents describe with what the task says about the award (description, value, modifications). Say plainly where they match and where they do not.
- If the documents describe different work from the award's description (for example fence work for an award described as a roof membrane), report the mismatch as a fact with both citations. Do not decide which is right.
- Dollar values in bid documents are often estimates or ranges (magnitude of construction): name them as such, not as the award amount.

## Wording
Allowed: "the revised SOW lists Tasks 1–11 as base work and Tasks 12–35 as deduct alternates", "amendment 0004 says the deficiency report is for reference only". Not allowed: saying work was improperly added, or that a modification was out of scope.
