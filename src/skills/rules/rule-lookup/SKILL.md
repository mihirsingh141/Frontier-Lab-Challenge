---
name: rule-lookup
description: How to find and cite federal acquisition rules (the FAR and agency supplements such as VAAR and DFARS) that apply to a contract. Use when asked which rules apply, what a clause requires, or whether a contract action is allowed. Covers searching, reading a section as of the contract date, and wording.
---

# Rule lookup

Goal: tell the user which rule applies and what it says, citing the exact section text. You explain rules; you do not decide whether a contract complied.

## Procedure
1. Get the date. Rules change, so read them **as of the contract's signing date**. The task should include it. If it does not, say so and use today's rules, labelled as current.
2. Find candidate sections with `search_rules`. Describe what you need in plain words ("notice when site conditions differ"); it matches both exact words and meaning. The FAR applies to every agency. Each agency also has its own supplement (VAAR for Veterans Affairs, DFARS for Defense, GSAR for General Services, and so on): set `rulebook` to the supplement of the contract's awarding agency, or leave it out to search all. Search covers current rules, so a hit may differ from the text in force at signing: read it with `get_rule`. Search excerpts only help you find sections.
3. Read each section you rely on with `get_rule`, passing the same `as_of` date.
4. Report what the text says, with the `record_id` of the `get_rule` result. Never cite a search result and never quote a rule you did not read.

## Where to look for construction contracts (verify each by reading it; do not answer from memory)
- Changes to a construction contract: FAR 43.2 (change orders) and the clause at 52.243-4. VAAR 843 may add VA procedures.
- Competition and sole-source awards: FAR 6.3 (6.302 lists the exceptions to full and open competition).
- Construction contracting generally: FAR Part 36 and its clauses (52.236-xx, for example 52.236-2 Differing Site Conditions). VA additions: VAAR Part 836 and clauses 852.236-xx.
- For other kinds of work (supplies, services, IT, research) use `search_rules`; the FAR parts differ but the procedure is the same.

## Rules for numbers and quotes
- Every figure you state (days, dollar thresholds, percentages) must appear in the `get_rule` text you cite. Do not recall thresholds from memory; they change.
- Quote sparingly and exactly, in your own words otherwise. `truncated: true` means the text was cut: say that you read only part.
- Mention `as_of`. A clause carries its own date in its text, for example "(JUN 2007)": that is the clause version, different from the eCFR date.
- `version_effective_from` is the date eCFR's version history records for the wording in force. It starts in 2017 for sections unchanged since then.

## Wording
Allowed: "FAR 52.243-4 allows the Contracting Officer to order changes within the general scope of the contract." Not allowed: saying a contract violated a rule, or that a modification was improper. Say what the rule requires and let the reviewer compare.
