---
name: competition-review
description: Procedure for describing how a VA construction contract was competed (offers received, competition type, set-aside) and how that compares with similar awards. Use when asked about competition, number of offers or bids, sole-source awards, set-asides or whether an award had little competition.
---

# Competition review

Goal: say how the award was competed and whether its number of offers is low **compared with similar awards competed the same way**, citing the records. You never decide that an award should have been competed differently. Use wording like "fewer offers than most similar awards", "warrants review".

## Procedure
1. Get the award's competition facts from the baseline with `execute_sql` (`agent.awards`): `number_of_offers`, `extent_competed`, `set_aside`, `pricing_type`. Use `get_award` only if the award is not in the baseline.
2. Compare with peers using the query below: awards **competed the same way** (same `extent_competed`) and of similar size **at award** (original obligation between half and double).
3. Return each fact with the `record_id` of the result it came from.

## Why peers must share the competition type
Awards that were not competed almost always have one offer: in this baseline 100% of NOT COMPETED and NOT COMPETED UNDER SAP awards, and 98.8% of NOT AVAILABLE FOR COMPETITION awards, report a single offer. Comparing a sole-source award with competed ones would always look alarming and say nothing. For a non-competed award, report how it was awarded and its set-aside, and leave the "why" to the rules analyst (FAR 6.3 lists the exceptions to competition).

## What the fields mean
- `number_of_offers`: offers received. One offer on a competed award is the usual sign of weak competition.
- `extent_competed`: most awards here are FULL AND OPEN COMPETITION AFTER EXCLUSION OF SOURCES, which means competition was limited to a group, usually by a set-aside.
- `set_aside`: who could bid. Most are SERVICE DISABLED VETERAN OWNED SMALL BUSINESS SET-ASIDE (the VA's Veterans First program). SDVOSB SOLE SOURCE and 8(A) SOLE SOURCE are not competed.
- `pricing_type`: almost every award is FIRM FIXED PRICE (1,315 of 1,319), so it does not tell awards apart.

## Rules for numbers
- Every figure in a claim must appear in a tool result you cite. Compute shares, medians and ranks in SQL.
- Say how many peers the comparison used. Fewer than 30 peers: say the sample is small.
- State the data date from `agent.baseline_runs` (`built_at`).

## Example: offers compared with similar awards competed the same way
```sql
WITH original AS (  -- size at award: modification 0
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
WHERE p.original_obligation BETWEEN me.original_obligation / 2 AND me.original_obligation * 2
  AND p.extent_competed = me.extent_competed
  AND p.piid <> me.piid
```
For 36C26124C0093 this returns 268 peers, 4 offers against a peer median of 3, and 14.2% of peers with a single offer.

## Wording
Allowed: "received 4 offers; the median among 268 similar-size awards competed the same way was 3", "was not competed (SDVOSB sole source)". Not allowed: collusion, steering, favoritism, or saying the award broke a rule.
