---
name: award-database
description: The baseline database of VA contract awards and how to answer from it with execute_sql. Has every table and column, query rules, rankings, and the peer comparisons for cost growth and competition. Use when a question needs award data of any kind (vendor, amounts, dates, description, solicitation number, rankings, counts, cost growth, modifications, offers, competition, set-asides), before your first execute_sql query.
---

# Award database

A read-only Postgres snapshot of VA definitive contracts in every industry from USAspending, schema `agent`.

## First rules
1. **Answer from `execute_sql` only.** The baseline already has every award's vendor, dates, amounts, ceiling, description and solicitation number. Call `get_award` or `get_award_transactions` (live USAspending) only when the award is not in the baseline, you need a field it lacks (such as funding office or parent contract), or the user asks for current figures. Never to double-check a SQL result.
2. **Cost growth is always a percentage.** Whenever you report how an award's cost grew, state `growth_24m` from `agent.award_growth` as a percentage (× 100, rounded in SQL), next to the original and 24-month dollar amounts. Do not work it out from transactions.

Goal: report what the records show, compared with similar awards where the question asks how an award stands, and cite every fact. You never decide that anything is wrong. Use wording like "warrants review", "higher than most similar awards".

## Tables

### agent.awards
One row per award.

| column | type | meaning |
|---|---|---|
| award_id | text | USAspending's ID, e.g. CONT_AWD_36C10D23C0005_3600_-NONE-_-NONE- |
| piid | text | the contract number, e.g. 36C26124C0093. Look awards up by this |
| recipient_name | text | the vendor |
| recipient_uei | text | the vendor's unique entity ID |
| awarding_office | text | the VA office that awarded it |
| naics_code | text | industry code |
| psc_code | text | product or service code |
| date_signed | date | the signing date; rules are read as of this date |
| total_obligation | numeric | money obligated to date, USD |
| base_and_all_options | numeric | the ceiling, USD |
| number_of_offers | integer | offers received |
| extent_competed | text | how it was competed, e.g. FULL AND OPEN COMPETITION AFTER EXCLUSION OF SOURCES (usually a set-aside), NOT COMPETED |
| set_aside | text | who could bid, e.g. SERVICE DISABLED VETERAN OWNED SMALL BUSINESS SET-ASIDE; SDVOSB SOLE SOURCE and 8(A) SOLE SOURCE are not competed |
| pricing_type | text | almost always FIRM FIXED PRICE (6,114 of 6,202), so it does not tell awards apart |
| description | text | the project title |
| solicitation_number | text | the bid package, e.g. 36C26124R0053; the document analyst needs it. Not the contract number |
| period_start | date | performance start |
| period_end | date | performance end |

### agent.transactions
Every action on an award.

| column | type | meaning |
|---|---|---|
| award_id | text | joins to agent.awards |
| transaction_id | text | the action's ID |
| modification_number | text | '0' is the original award; later numbers are modifications |
| action_date | date | when the action was signed |
| action_type | text | e.g. CHANGE ORDER, EXERCISE AN OPTION, FUNDING ONLY ACTION; empty for the original award |
| amount | numeric | the obligation this action added (negative removes money), USD |

### agent.award_growth
Awards with a full 24 months of history. Recent awards are missing.

| column | type | meaning |
|---|---|---|
| award_id | text | joins to agent.awards |
| piid | text | the contract number |
| recipient_name | text | the vendor |
| awarded_on | date | the signing date |
| original_obligation | numeric | obligated at award (modification 0), USD |
| obligation_at_24_months | numeric | obligated 24 months after award, USD |
| growth_24m | numeric | a ratio: 0.213 means 21.3% growth |

### agent.baseline_runs
When the snapshot was built.

| column | type | meaning |
|---|---|---|
| built_at | timestamptz | when the baseline was built: the data date to state |
| awards | bigint | awards in the baseline |
| scope | jsonb | agency, dates and filters used |

Every table also has `dataset` and `run_id`, which identify the snapshot; you only need `dataset` to
join views, and here: `baseline_runs` has one row per dataset (normally just `va`), so state the
date and award count of the dataset your awards came from.

## Query rules
- Use only the columns listed above. There is no `contract_number` (it is `piid`) and no `record_id` column: `record_id` comes back with each result.
- `agent.transactions` has no `piid`: join to `agent.awards` for it. In a join, prefix every column with its table (`a.piid`, `g.award_id`), or it is ambiguous.
- `baseline_runs.scope` is jsonb: select it as it is; `min` and `max` do not work on it.
- Only SELECT works. Results are capped at 50 rows: use aggregates (count, avg, percentile_cont) rather than listing rows.
- Every figure in a claim must appear in a result you cite. Compute percentages, ratios, ranks and counts in SQL; never in your head.
- Cite the `record_id` each result returns.
- State the data date (`built_at`).
- Live lookups: see first rule 1. Never look up every row of a SQL result.

## Lookups and rankings
- A single award: `SELECT * FROM agent.awards WHERE piid = '36C26124C0093'`.
- "Most expensive" means the most money obligated: rank by `total_obligation` unless the user asks for the ceiling (`base_and_all_options`). Say which measure you used.
- Return the rank from SQL, so every figure in a claim is in the result. One query is enough.

```sql
SELECT rank() OVER (ORDER BY total_obligation DESC) AS rank,
       piid, recipient_name, description, date_signed, total_obligation
FROM agent.awards
ORDER BY total_obligation DESC
LIMIT 5
```

The baseline holds every industry (`naics_code`), from building work to research and IT. A ranking or count over all awards mixes them: filter by `naics_code` when the question is about one kind of work (general building construction is 236220; all construction codes start with 23), and otherwise say that the result covers every industry.

## Comparing with similar awards
Say how many peers the comparison used; fewer than 30 is a small sample, so say so. Never compare across industries or very different sizes: peers are awards with the **same `naics_code`** whose original obligation is between half and double the award's.

### Cost growth
Use `agent.award_growth`. If the award is missing from it the query returns NULLs: say the comparison is unavailable (under 24 months of history) and do not guess.

Report growth as a percentage (see first rule 2).

```sql
WITH growth AS (  -- award_growth has no industry code, so take it from awards
  SELECT g.*, a.naics_code FROM agent.award_growth g JOIN agent.awards a USING (dataset, award_id)
), me AS (
  SELECT naics_code, original_obligation, growth_24m FROM growth WHERE piid = '36C77624C0113'
)
SELECT count(*) AS peers,
       round(100 * (SELECT growth_24m FROM me), 1) AS award_growth_pct,
       round(100 * percentile_cont(0.5) WITHIN GROUP (ORDER BY g.growth_24m)::numeric, 1) AS peer_median_pct,
       round(100 * avg((g.growth_24m <= (SELECT growth_24m FROM me))::int)::numeric, 0) AS percent_of_peers_at_or_below
FROM growth g, me
WHERE g.naics_code = me.naics_code
  AND g.original_obligation BETWEEN me.original_obligation / 2 AND me.original_obligation * 2
  AND g.piid <> '36C77624C0113'
```
Write "21.3%" only if the query returned 21.3.

### Competition
Peers must also be **competed the same way** (same `extent_competed`). Awards that were not competed almost always have one offer (in this baseline 100% of NOT COMPETED and NOT COMPETED UNDER SAP awards, and 98.9% of NOT AVAILABLE FOR COMPETITION), so mixing them in says nothing. For a non-competed award, report how it was awarded and its set-aside, and leave the "why" to the rules analyst (FAR 6.3 lists the exceptions). One offer on a competed award is the usual sign of weak competition.

Size here is the original obligation from `agent.transactions` (modification 0), because `award_growth` lacks recent awards.

```sql
WITH original AS (
  SELECT award_id, sum(amount) AS original_obligation
  FROM agent.transactions WHERE modification_number = '0' GROUP BY award_id
), awards AS (
  SELECT a.*, o.original_obligation FROM agent.awards a JOIN original o USING (award_id)
), me AS (
  SELECT * FROM awards WHERE piid = '36C26124C0093'
)
SELECT count(*) AS peers,
       (SELECT number_of_offers FROM me) AS award_offers,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY p.number_of_offers) AS peer_median_offers,
       round(100 * avg((p.number_of_offers = 1)::int), 1) AS peer_single_offer_pct,
       round(100 * avg((p.number_of_offers <= (SELECT number_of_offers FROM me))::int), 1)
         AS pct_of_peers_with_as_few_or_fewer_offers
FROM awards p, me
WHERE p.naics_code = me.naics_code
  AND p.original_obligation BETWEEN me.original_obligation / 2 AND me.original_obligation * 2
  AND p.extent_competed = me.extent_competed
  AND p.piid <> me.piid
```
For 36C26124C0093 this returns 268 peers, 4 offers against a peer median of 3, and 14.2% of peers with a single offer.

## Wording
Allowed: "grew 21.3% in 24 months, higher than 96% of 246 similar-size awards", "received 4 offers; the median among 268 similar-size awards competed the same way was 3", "was not competed (SDVOSB sole source)".
Not allowed: fraud, waste, wrongdoing, intent, collusion, steering, favoritism, or saying an award broke a rule.
