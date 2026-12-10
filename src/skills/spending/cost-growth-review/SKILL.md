---
name: cost-growth-review
description: Procedure for judging whether a VA construction contract's cost growth warrants review. Use when asked about cost growth, modifications, overruns, or how an award compares with similar awards. Includes the baseline database schema and example queries.
---

# Cost growth review

Goal: say whether an award's growth looks unusual **compared with similar awards**, and cite the records. You never decide that anything is wrong. Use wording like "warrants review", "is higher than most similar awards".

## Procedure
1. Look the award up in the baseline with `execute_sql` (`agent.awards`, and `agent.transactions` for its modification history; modification 0 is the original award).
2. Compare with peers using `execute_sql` (schema below). Peers are awards with a similar original size: between half and double the award's original obligation.
3. Use `get_award` / `get_award_transactions` (live USAspending) only as a fallback: the award is not in the baseline, you need a field the baseline lacks (such as funding office or parent contract), or the user asks for current figures. The baseline is a snapshot (see `built_at`).
4. Return each fact with the `record_id` of the result it came from.

## Rankings ("top 5", "largest", "most expensive")
- "Most expensive" means the most money obligated: rank by `total_obligation` unless the user asks for the ceiling (`base_and_all_options`). Say which measure you used.
- Return the rank from SQL, so every figure in a claim is in the result: `rank() OVER (ORDER BY total_obligation DESC) AS rank`.
- One query is enough. Do not look up each ranked contract with `get_award`.

```sql
SELECT rank() OVER (ORDER BY total_obligation DESC) AS rank,
       piid, recipient_name, description, date_signed, total_obligation
FROM agent.awards
ORDER BY total_obligation DESC
LIMIT 5
```

## Rules for numbers
- Every figure in a claim must appear in a tool result you cite. Do not do arithmetic in your head.
  If you need a percentage, a ratio, a rank or a count, compute it in SQL so it appears in a result.
- `growth_24m` is a ratio: 0.213 means 21.3%. Write "21.3%" only if your query returned 21.3 (for example `round(100 * growth_24m, 1)`).
- Say how many peers the comparison used. Fewer than 30 peers: say the sample is small.
- State the data date: results carry `data_as_of`; the baseline has `built_at` in `agent.baseline_runs`.

## Baseline database (Postgres, read-only, schema `agent`)
Only SELECT works. Results are capped at 50 rows: use aggregates.

`agent.awards` (one row per award): award_id, piid (contract number), recipient_name, recipient_uei, awarding_office, naics_code, psc_code, date_signed, total_obligation, base_and_all_options (ceiling), number_of_offers, extent_competed, set_aside, pricing_type, description (project title), solicitation_number (links to bid documents), period_start, period_end.

`agent.transactions` (every change): award_id, transaction_id, modification_number ('0' = original award), action_date, action_type, amount.

`agent.award_growth` (awards with a full 24 months of history): award_id, piid, recipient_name, awarded_on, original_obligation, obligation_at_24_months, growth_24m (ratio).

`agent.baseline_runs`: dataset, built_at, awards, scope.

Amounts are USD. Not every award is in `award_growth` (recent awards lack 24 months).

## Example: where an award stands among similar-size peers
```sql
WITH me AS (
  SELECT original_obligation, growth_24m FROM agent.award_growth WHERE piid = '36C77624C0113'
)
SELECT count(*) AS peers,
       round(100 * (SELECT growth_24m FROM me), 1) AS award_growth_pct,
       round(100 * percentile_cont(0.5) WITHIN GROUP (ORDER BY g.growth_24m)::numeric, 1) AS peer_median_pct,
       round(100 * avg((g.growth_24m <= (SELECT growth_24m FROM me))::int)::numeric, 0) AS percent_of_peers_at_or_below
FROM agent.award_growth g, me
WHERE g.original_obligation BETWEEN me.original_obligation / 2 AND me.original_obligation * 2
  AND g.piid <> '36C77624C0113'
```
If the award is missing from `award_growth` the query returns NULLs: say the comparison is unavailable and why, do not guess.

## Wording
Allowed: "grew 21.3% in 24 months, higher than 94% of 457 similar-size awards". Not allowed: fraud, waste, wrongdoing, intent.
